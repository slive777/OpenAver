"""core/after_write.py — 寫完一部片之後的收尾路線表（235c CD-3）。

哪條寫入路要做哪幾件看 ROUTES；加一件收尾＝Route 加一欄＋一支函式＋_STEPS 一列。
每件各自失敗各自記日誌，其他件照做、呼叫端照樣成功。

不在表上、留在寫入本體的：封面快照、標籤寫進 NFO（少了資料就不對，寫入失敗也要做）。
更新片庫、更新這部片、改路徑、只下載劇照不接表。
"""
from dataclasses import dataclass
from typing import Callable, NamedTuple, Optional

from core import thumbnail_cache
from core.ai_services import post_ingest
from core.config import load_config
from core.cover_signature import commit_cover, drop_thumbs
from core.database import VideoRepository, organize_failures
from core.focal_trigger import maybe_submit_video_focal
from core.logger import get_logger
from core.media_probe_trigger import maybe_submit_media_probe
from core.organize_shared import Shared, carry_manual_crop
from core.path_utils import uri_to_local_fs_path
from core.readonly_source import readonly_source_prefixes, writable_source_prefixes

logger = get_logger(__name__)


class Route(NamedTuple):
    thumb: bool = False        # 清牆上縮圖
    cover: bool = False        # 換封面收尾
    shared_crop: bool = False  # 抄共用封面的手動裁切
    focal: bool = False        # 排對焦
    probe: bool = False        # 讀影片資訊
    ai: Optional[str] = None   # post_ingest 的 route；None＝不做
    faces: bool = False        # AI 裡跑人臉對焦，連不上就發通知
    memory: bool = False       # 清「查不到」記憶
    wishlist: bool = False     # 移書籤


ROUTES: dict[str, Route] = {
    # 整理
    "organize": Route(cover=True, shared_crop=True, focal=True, probe=True, ai="scrape_single", memory=True),
    "auto_organize": Route(cover=True, shared_crop=True, probe=True, ai="auto_organize", faces=True, memory=True),
    # 補完（封面寫在本體裡）
    "rescrape": Route(thumb=True, ai="enrich_rescrape", wishlist=True),
    "fill": Route(thumb=True, wishlist=True),
    "batch": Route(thumb=True),
    # 唯讀來源的補完
    "readonly_rescrape": Route(thumb=True, ai="readonly_rescrape", wishlist=True),
    "readonly_fill": Route(thumb=True, wishlist=True),
    "readonly_batch": Route(thumb=True),
}


@dataclass
class Written:
    """這次寫了什麼。前五個每條路都要給（漏給就報錯，不會默默少做）。"""
    video_uri: str                  # 片庫的 key
    repo: VideoRepository
    path_mappings: Optional[dict]
    number: str
    ok: bool                        # 寫入成功；False（查無、沒寫成）就一件都不做
    maker: Optional[str] = None
    synced: Optional[bool] = None   # 整理：有沒有進片庫；補完不給
    before: Optional[dict] = None   # snapshot_cover 的結果
    wrote_cover: bool = False
    old_uri: Optional[str] = None
    target_file: Optional[str] = None
    shared: Optional[Shared] = None
    skip_translate: bool = False
    keep_nfo: bool = False
    reconcile: Optional[Callable[[], None]] = None
    gallery: Optional[dict] = None  # 算唯讀前綴用；None＝現讀設定


def _thumb(route: Route, w: Written) -> None:
    thumbnail_cache.invalidate(w.old_uri or w.video_uri)


def _cover(route: Route, w: Written) -> None:
    if w.synced:
        commit_cover(
            w.repo, w.video_uri, w.before or {}, w.path_mappings,
            wrote=w.wrote_cover, old_uri=w.old_uri, submit_focal=False,
        )
    elif w.wrote_cover:  # 沒進片庫：裁切和簽章不動，但牆上不能停在舊圖
        drop_thumbs({w.old_uri or w.video_uri, w.video_uri})


def _shared_crop(route: Route, w: Written) -> None:
    if w.synced and w.shared:
        carry_manual_crop(w.shared, w.target_file)


def _focal(route: Route, w: Written) -> None:
    """首刮 focal。分析的檔與 expected URI 一律讀回片庫的 row.cover_path（CD-99b-4）：

    入庫掃描可能挑到跟剛下載那張不同的 poster／fanart，不能拿寫入結果的 cover_path。
    """
    if not w.synced:
        return
    row = w.repo.get_by_path(w.video_uri)
    if row and row.cover_path:
        maybe_submit_video_focal(
            w.number, w.maker, row.path,
            uri_to_local_fs_path(row.cover_path, w.path_mappings),
            cover_path_uri=row.cover_path,
        )


def _probe(route: Route, w: Written) -> None:
    if not w.synced:
        return
    gallery = w.gallery if w.gallery is not None else load_config().get("gallery", {}) or {}
    mappings = w.path_mappings or {}
    maybe_submit_media_probe(
        w.video_uri,
        readonly_prefixes=readonly_source_prefixes(gallery, mappings),
        writable_prefixes=writable_source_prefixes(gallery, mappings),
        path_mappings=mappings,
    )


def _ai(route: Route, w: Written) -> None:
    if w.synced is False:  # 整理沒進片庫就不做
        return
    post_ingest.run_after_ingest(
        w.video_uri, route=route.ai, skip_faces=not route.faces, notify=route.faces,
        skip_translate=w.skip_translate, keep_nfo=w.keep_nfo)


def _memory(route: Route, w: Written) -> None:
    organize_failures.clear_on_success(w.number)


def _wishlist(route: Route, w: Written) -> None:
    if w.reconcile:
        w.reconcile()


# 順序固定：換封面先決定這張卡自己的裁切，抄來的才不會又被清掉；排對焦要讀最後的結果。
_STEPS = (
    ("thumb", _thumb),
    ("cover", _cover),
    ("shared_crop", _shared_crop),
    ("focal", _focal),
    ("probe", _probe),
    ("ai", _ai),
    ("memory", _memory),
    ("wishlist", _wishlist),
)


def after_write(name: str, written: Written) -> None:
    """照 ROUTES[name] 做收尾。沒寫成就一件都不做；不往外拋。"""
    if not written.ok:
        return
    route = ROUTES[name]
    for field, step in _STEPS:
        if not getattr(route, field):
            continue
        try:
            step(route, written)
        except Exception:
            logger.warning(
                "[after_write] %s 的 %s 失敗（不影響寫入結果）: %s %s",
                name, field, written.number, written.video_uri, exc_info=True,
            )
