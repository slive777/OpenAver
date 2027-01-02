"""
Showcase API 路由 - 影片展示資料端點

端點：
- GET /api/showcase/videos        — 取得所有影片資料（供 Showcase 頁面客戶端渲染）
- GET /api/showcase/video?path=   — 取得單筆影片資料（供 T3 enrich 後刷新卡片）
"""

import hashlib
import os
import threading
import uuid
from typing import Callable, Optional
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from core.cover_attributes import effective_tags, is_source_4k_tag, is_version_kind_tag, version_kinds
from core.tag_display import display_tags, load_context
from core.cover_signature import cover_version_suffix
from core.database import VideoRepository, get_db_path, init_db
from core.database.version_tracker import (
    compute_db_fingerprint,
    compute_etag,
    get_showcase_revision,
)
from core.media_probe import resolution_tier, video_codec_label
from core.path_utils import (
    is_path_under_dir,
    uri_to_local_fs_path,
)
from core.logger import get_logger
from core.platform_info import DSM_PERMISSION_HINT, LINUX_PERMISSION_HINT, is_headless_server, is_synology
from core.config import load_config, get_gallery_source_paths, get_configured_gallery_dirs, normalize_external_manager, STEM_IMAGE_MODES
from core.sample_images import sample_image_urls
from core.title_writeback import apply_title_writeback
from core.user_tags_write import hold_nfo_write
from core.title_writeback import needs_translate as _needs_translate
from core.video_nfo_locate import locate_readonly_nfo
from core.focal import device_state, format_focal, parse_focal
from core.focal.subprocess_runner import run_detection
from core.poster_refresh import refresh_poster
from core.readonly_paths import resolve_owning_output_root
from core import thumbnail_cache
from core.library_titles import tier_of_from_probe
from core.multipart_group import resolve_group
from core.version_group import group_number, group_works, lead_member, resolve_work, version_containing, work_best_rating, work_user_tags
from web.showcase_list import ListScope, ReadyList

logger = get_logger(__name__)

router = APIRouter(prefix="/api/showcase", tags=["showcase"])
_WEB_LIST = ReadyList()


def _default_encode(s: str) -> str:
    return quote(s, safe='')


_QUERY_ASCII_TABLE = str.maketrans({i: quote(chr(i), safe='') for i in range(128)})


def _query_value(s: str) -> str:
    return s.translate(_QUERY_ASCII_TABLE)


class DetectFocalRequest(BaseModel):
    """POST /video/detect-focal body：path（DB key，Codex P0 絕不當檔案路徑開啟）。"""
    path: str


class ManualFocalRequest(BaseModel):
    """POST /video/save-focal body：path（DB key）+ focal（'x.xxxx,y.xxxx' 格式字串）+
    expected_cover_path（Codex PR#107 第二輪 P2：使用者開遮罩當下觀察到的
    row.cover_path，DB-key file:/// URI 或空字串；必填、不可省略——見
    VideoRepository.update_manual_focal 的 cover compare-and-store 說明）。"""
    path: str
    focal: str
    expected_cover_path: str


class TitleWritebackRequest(BaseModel):
    """POST /video/title body：file_path（DB key）+ title（新標題）+ original_title 三態
    （None＝沿用；""＝清空；非空＝設定）。"""
    file_path: str
    title: str
    original_title: Optional[str] = None


def _serialize_video(v, path_mappings: dict, enabled: bool = False, probe=None, cover_sig=None, encode: Callable[[str], str] = _default_encode) -> dict:
    """將 Video ORM 物件序列化為前端 JSON dict（列表端點與單筆端點共用）。

    feature/71 T4：thumbnail_cache_enabled 開關決定 cover_url 走 thumb / image 分支。
    - enabled  → cover_url 指向 T3 /api/gallery/thumb?path=<quote(v.path)>（thumb key = video path）
    - disabled → 維持現狀 /api/gallery/image?path=<quote(uri_to_local_fs_path(v.cover_path, path_mappings))>（字節不變）
    cover_full_url 恆原圖（不受 flag 影響），供 T6 燈箱 blur-up 上層淡入用。

    probe：MediaProbeView 或 None。六個探針衍生鍵只在 probe.is_ok_current 時有值。
    """
    cover_url = ""
    cover_full_url = ""
    if v.cover_path:
        original_url = f"/api/gallery/image?path={encode(uri_to_local_fs_path(v.cover_path, path_mappings))}"
        cover_full_url = original_url + cover_version_suffix(cover_sig)
        if enabled:
            cover_url = f"/api/gallery/thumb?path={encode(v.path)}"
        else:
            cover_url = cover_full_url

    sample_urls = sample_image_urls(v.sample_images, path_mappings, encode=encode)

    resolution_tier_val = None
    media_width = None
    media_height = None
    media_codec = None
    media_duration_min = None
    if probe is not None and probe.is_ok_current:
        resolution_tier_val = resolution_tier(probe.media_width, probe.media_height)
        media_width = probe.media_width
        media_height = probe.media_height
        codec_label = video_codec_label(probe.media_video_format)
        media_codec = codec_label or None
        if probe.media_duration_ms is not None:
            mins = round(probe.media_duration_ms / 60000)
            media_duration_min = mins if mins >= 1 else None

    duration = media_duration_min if media_duration_min is not None else v.duration

    return {
        "path": v.path,                                          # file:/// URI（開啟影片用）
        "title": v.title,
        "original_title": v.original_title,
        "actresses": ','.join(v.actresses) if v.actresses else '',  # 逗號分隔字串
        "number": v.number or '',
        "maker": v.maker,
        "release_date": v.release_date,
        "tags": ','.join(t for t in (v.tags or []) if not is_source_4k_tag(t)),
        "size": v.size_bytes,
        "cover_url": cover_url,                                  # enabled→thumb / disabled→image
        "cover_full_url": cover_full_url,                        # 恆原圖 /api/gallery/image?path=...（T6 燈箱）
        "mtime": int(v.mtime) if v.mtime else 0,                 # Unix timestamp 整數
        "director": v.director or '',
        "duration": duration,                                    # 實際片長優先、無則來源；None 時前端隱藏
        "series": v.series or '',
        "label": v.label or '',
        "sample_images": sample_urls,
        "user_tags": v.user_tags or [],              # list[str]，空時回空 list
        "user_rating": v.user_rating or 0,            # 精選標記（spec-123）；無條件輸出，未精選為 0（FE-ALPINE-06）
        "has_cover": bool(v.cover_path),             # DB 初判（不做 IO）
        "has_nfo": (v.nfo_mtime or 0) > 0,          # 對齊 41a nfo_mtime 寫入契約，防禦 NULL
        "needs_translate": _needs_translate(v.title, v.original_title, v.nfo_mtime, v.number or ''),  # 無條件輸出（FE-ALPINE-06）
        "auto_focal": v.auto_focal,                  # canonical "x,y" 4dp 字串或 ''（98b：前端 focalObjectPosition 消費）
        "crop_mode": v.crop_mode,                    # 'auto' | 'default'（98b：default 退 baseline 右裁）
        "has_plot": v.has_plot is True,              # 187b：後端不輸出三態（NULL→false；FE-ALPINE-06）
        "resolution_tier": resolution_tier_val,
        "media_width": media_width,
        "media_height": media_height,
        "media_codec": media_codec,
        "media_duration_min": media_duration_min,
        "source_duration": v.duration,
    }


_BORROWED_FIELDS = (
    "title", "original_title", "actresses", "maker", "release_date", "director", "series", "label",
    "cover_url", "cover_full_url", "has_cover", "auto_focal", "crop_mode",
)


def _merge_borrowed_tags(source_tags_csv: str, target_member, path_mappings: dict) -> str:
    """借用來源的 tags 先剝版本類，再補上目標成員自己的版本類 tags（保序去重）。"""
    src_tags = [t for t in source_tags_csv.split(",") if t and not is_version_kind_tag(t)]
    own_kinds = [
        t for t in effective_tags(
            os.path.basename(uri_to_local_fs_path(target_member.path, path_mappings)),
            target_member.tags or [],
        )
        if is_version_kind_tag(t)
    ]
    return ",".join(dict.fromkeys(src_tags + own_kinds))


def _group_display_duration(members) -> Optional[int]:
    """多段組顯示片長：各段來源片長最大值優先；全空且全部探針有效才用探針加總（CD-5）。"""
    source_max = max((m.duration for m in members if m.duration is not None and m.duration > 0), default=None)
    if source_max is not None:
        return source_max
    probes = [getattr(m, "probe", None) for m in members]
    if all(p is not None and p.is_ok_current and p.media_duration_ms is not None for p in probes):
        mins = round(sum(p.media_duration_ms for p in probes) / 60000)
        return mins if mins >= 1 else None
    return None


def _member_sig(group) -> str:
    """分組成員指紋：≥2 成員取排序後 DB-key URI 以換行串接的 sha256 前 10 hex；否則 'single'（CD-10）。"""
    paths = sorted(m.path for m in group.members)
    if len(paths) < 2:
        return "single"
    return hashlib.sha256("\n".join(paths).encode("utf-8")).hexdigest()[:10]


def _serialize_group(group, path_mappings: dict, enabled: bool = False, probe=None, cover_sig=None, encode: Callable[[str], str] = _default_encode, sig_of=None) -> dict:
    """將 VideoGroup 序列化為前端 JSON dict（feature/122，CD-122-4）。

    以 `group.members[0]`（part-1，group_rows 已依 part_number 升冪排序）的
    `_serialize_video()` 結果為基底，只在**真的多段時**覆寫 `size`（各段 size_bytes 加總，`or 0`
    是必要防禦——`Video.from_row()` 對 DB NULL 不做防禦，size_bytes 可能是 None）
    與新增 `part_tokens`。多段時 `duration` 改回來源片長（`source_duration`），
    `media_duration_min` 清成 null——第一段實際長度不是整組片長，避免前端誤用。
    單檔片：members==[v]、part_tokens==[]，輸出與今天 `_serialize_video(v, ...)`
    逐鍵逐值相同，只多 `part_tokens: []` 一個新鍵（AC-4）。
    probe 對應 members[0].path（與序列化基底同一段）。
    """
    first = group.members[0]
    base = _serialize_video(first, path_mappings, enabled, probe=probe, cover_sig=cover_sig, encode=encode)
    base['number'] = group_number(group) or ''
    lead = lead_member(group)
    if (first.nfo_mtime or 0) <= 0 and lead is not first:
        lead_dict = _serialize_video(
            lead, path_mappings, enabled, probe=None,
            cover_sig=(sig_of(lead.path) if sig_of else None), encode=encode,
        )
        for key in _BORROWED_FIELDS:
            base[key] = lead_dict[key]
        base['tags'] = _merge_borrowed_tags(lead_dict['tags'], first, path_mappings)
        base['borrowed_from'] = lead.path
    # 單檔片不碰 size：`_serialize_video()` 原樣傳 `v.size_bytes`（DB NULL → None），
    # 套 `or 0` 會把 None 變 0，違反 AC-4「單檔片逐位元組不變」的字面契約。
    # 只有真的多段時才加總，`or 0` 的 NULL 防禦留在那條路上（T2 review P3）。
    if len(group.members) > 1:
        crop_src = next((m for m in group.members if m.crop_mode == "manual"), lead)
        base['auto_focal'] = crop_src.auto_focal
        base['crop_mode'] = crop_src.crop_mode
        base['size'] = sum(m.size_bytes or 0 for m in group.members)
        base['duration'] = _group_display_duration(group.members)
        base['media_duration_min'] = None
        base['member_sig'] = _member_sig(group)
        base['member_paths'] = [m.path for m in group.members]
    base['part_tokens'] = group.part_tokens
    return base


def _serialize_work_versions(work, path_mappings, enabled, probe_of, prefixes=None, sig_of=None, encode: Callable[[str], str] = _default_encode):
    """各版本 dict（CD-198b-6／7）：以 `_serialize_group()` 為底，不含 `versions` 鍵。

    自己沒 NFO 且別版有資料（`work.data_source is not None`）→ 沿用來源版本的
    D2 欄位（`borrowed_from` 記來源 `members[0].path`）；其餘維持自己的。
    `size`／`mtime`／探針衍生鍵等永遠是自己的，不沿用。只顯示：不寫 DB、不寫檔。
    多版本的每個版本都帶作品層 `user_rating`／`user_tags` 聯集與 `version_kinds`。
    單版本：原輸出 ＋ `borrowed_from: ''`，不算 kinds、不排序、不改既有鍵的值。
    """
    from core.source_reachability import owning_source_index

    work_rating = work_best_rating(work)
    work_tags = work_user_tags(work)
    if len(work.versions) == 1:
        first_path = work.versions[0].members[0].path
        item = _serialize_group(work.versions[0], path_mappings, enabled, probe=probe_of(first_path), cover_sig=sig_of(first_path) if sig_of else None, encode=encode, sig_of=sig_of)
        item.update(user_rating=work_rating, user_tags=work_tags)
        item.setdefault("borrowed_from", "")
        return [item]
    bases = [_serialize_group(g, path_mappings, enabled, probe=probe_of(g.members[0].path), cover_sig=sig_of(g.members[0].path) if sig_of else None, encode=encode, sig_of=sig_of) for g in work.versions]
    source = bases[work.data_source] if work.data_source is not None else None
    items = []
    for index, base in enumerate(bases):
        first = work.versions[index].members[0]
        item = dict(base)
        if source is not None and (lead_member(work.versions[index]).nfo_mtime or 0) <= 0:
            for key in _BORROWED_FIELDS:
                item[key] = source[key]
            item["tags"] = _merge_borrowed_tags(source["tags"], first, path_mappings)
            item["borrowed_from"] = source["path"]
        else:
            item["borrowed_from"] = base.get("borrowed_from", "")
        item["user_rating"] = work_rating
        item["user_tags"] = work_tags
        item["version_kinds"] = list(version_kinds(os.path.basename(uri_to_local_fs_path(first.path, path_mappings)), first.tags or []))
        if prefixes is not None:
            idx = owning_source_index(first.path, prefixes)
            if idx is not None:
                item["src"] = idx
        items.append(item)
    return items


def _serialize_work(work, top_index, path_mappings, enabled, probe_of, prefixes=None, sig_of=None, encode: Callable[[str], str] = _default_encode):
    """一部作品的頂層 dict：某版本 dict 的淺拷貝 ＋ `versions`（CD-198b-7）。

    多版本：`versions` 為全部版本 dict（不含 `versions` 鍵）；`size`／`mtime`／
    `part_tokens` 都是各版本自己的，不加總。單版本：`versions: []`。
    """
    version_dicts = _serialize_work_versions(work, path_mappings, enabled, probe_of, prefixes=prefixes, sig_of=sig_of, encode=encode)
    top = dict(version_dicts[top_index])
    top["versions"] = version_dicts if len(work.versions) > 1 else []
    return top


def attach_tags_display(item, ctx) -> None:
    for target in [item, *(item.get("versions") or [])]:
        target["tags_display"] = ",".join(display_tags(target["tags"].split(","), ctx))


def _etag_matches(if_none_match: str, etag: str) -> bool:
    """比對 `If-None-Match` 語意（抄 Starlette `StaticFiles.is_not_modified()` 的比對方式，
    不 import 該函式本身——它綁定 `FileResponse` 用的 `Headers` 型別，這裡是手寫 JSON 端點）。

    依逗號拆多值、去除頭尾空白與 `W/` 弱驗證前綴，逐一比對是否等於 `etag`。
    """
    if not if_none_match:
        return False
    return etag in [tag.strip().removeprefix("W/") for tag in if_none_match.split(",")]


def _card(
    work,
    scope: ListScope,
    probe_of,
    sig_of,
    encode: Callable[[str], str] = _default_encode,
    path_mappings: Optional[dict] = None,
    prefixes: Optional[list] = None,
) -> dict:
    from core.source_reachability import owning_source_index

    mappings = dict(scope.path_mappings) if path_mappings is None else path_mappings
    prefix_list = list(scope.prefixes) if prefixes is None else prefixes
    item = _serialize_work(
        work,
        0,
        mappings,
        scope.thumb_enabled,
        probe_of,
        prefixes=prefix_list,
        sig_of=sig_of,
        encode=encode,
    )
    attach_tags_display(item, scope.tag_ctx)
    if len(work.versions) == 1:
        idx = owning_source_index(item["path"], prefix_list)
        if idx is not None:
            item["src"] = idx
    return item


@router.get("/videos")
def get_videos(request: Request):
    """取得所有影片資料（用於 Showcase 頁面客戶端渲染）。

    帶 ETag：
    - `?for=web` 走 `_WEB_LIST` 保留的壓縮清單，ETag＝未壓縮內容的 sha256（加書籤等
      不改牆面的寫入仍回 304）。
    - 其他呼叫端（AI／curl）維持每次整庫現做，ETag＝門鑰匙（revision＋DB 指紋＋投影）。
    """
    try:
        db_path = get_db_path()

        # 空庫情境：資料庫檔案不存在
        if not db_path.exists():
            return JSONResponse({
                "success": True,
                "videos": [],
                "total": 0
            })

        init_db(db_path)  # 確保 schema 存在（防止半毀損 DB）

        for_web = request.query_params.get("for") == "web"

        def door():
            config = load_config()
            gallery_config = config.get('gallery', {})
            configured_dir_uris, path_mappings = get_configured_gallery_dirs(config)
            thumb_enabled = config.get('thumbnail_cache_enabled', False)
            projection = {
                "directories": get_gallery_source_paths(gallery_config),
                "path_mappings": list(path_mappings.items()),
                "thumbnail_cache_enabled": thumb_enabled,
            }
            if for_web:
                projection["url_form"] = "web"
            key = compute_etag(get_showcase_revision(), compute_db_fingerprint(db_path), projection)
            return key, (gallery_config, configured_dir_uris, path_mappings, thumb_enabled)

        from core.source_reachability import source_keys_and_prefixes

        if for_web:
            def load(cfg):
                gallery_config, configured_dir_uris, path_mappings, thumb_enabled = cfg
                ctx = load_context(db_path)
                sources, prefixes = source_keys_and_prefixes(gallery_config)
                scope = ListScope(
                    dir_uris=frozenset(configured_dir_uris),
                    path_mappings=tuple(path_mappings.items()),
                    sources=tuple(sources),
                    prefixes=tuple(prefixes),
                    thumb_enabled=bool(thumb_enabled),
                    tag_ctx=ctx,
                )
                return scope, VideoRepository(db_path).get_wall_rows()

            card_ctx: list = []

            def web_card(work, scope, probe_of, sig_of):
                if not card_ctx:
                    card_ctx.extend((dict(scope.path_mappings), list(scope.prefixes)))
                return _card(
                    work,
                    scope,
                    probe_of,
                    sig_of,
                    encode=_query_value,
                    path_mappings=card_ctx[0],
                    prefixes=card_ctx[1],
                )

            ready = _WEB_LIST.get(door, load, web_card)
            if _etag_matches(request.headers.get("if-none-match"), ready.etag):
                return Response(status_code=304, headers={"ETag": ready.etag, "Cache-Control": "no-cache"})
            return ready.response(request.headers.get("accept-encoding", ""))

        etag, (gallery_config, configured_dir_uris, path_mappings, thumb_enabled) = door()
        if _etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers={"ETag": etag, "Cache-Control": "no-cache"})

        ctx = load_context(db_path)
        repo = VideoRepository(db_path)
        all_videos = [v for v in repo.get_all()
                      if any(is_path_under_dir(v.path, uri) for uri in configured_dir_uris)]

        sources, prefixes = source_keys_and_prefixes(gallery_config)
        scope = ListScope(
            dir_uris=frozenset(configured_dir_uris),
            path_mappings=tuple(path_mappings.items()),
            sources=tuple(sources),
            prefixes=tuple(prefixes),
            thumb_enabled=bool(thumb_enabled),
            tag_ctx=ctx,
        )
        probe_map = repo.get_media_probe_map()
        tier_of = tier_of_from_probe(probe_map.get)

        # feature/198b：分組在作品層收斂（CD-198b-7）——同資料夾同番號的多個版本
        # 收成一部作品，頂層為預設版本（`top_index=0`），`total` 為作品數。
        fs_path_of = lambda v: uri_to_local_fs_path(v.path, path_mappings)
        probe_of = probe_map.get
        sig_map = repo.get_cover_sig_map()
        sig_of = sig_map.get
        prefix_list = list(scope.prefixes)
        videos_json = [
            _card(work, scope, probe_of, sig_of, encode=_default_encode, path_mappings=path_mappings, prefixes=prefix_list)
            for work in group_works(all_videos, fs_path_of, tier_of)
        ]

        resp = JSONResponse({
            "success": True,
            "videos": videos_json,
            "total": len(videos_json),
            "sources": sources,
            "hidden_tags": sorted(ctx.hidden),
        })
        resp.headers["ETag"] = etag
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    except Exception as e:
        logger.error("取得影片資料失敗: %s", e)
        return JSONResponse({
            "success": False,
            "error": "取得影片資料失敗",
            "videos": [],
            "total": 0
        }, status_code=500)


@router.get("/video")
def get_video(path: str = Query(..., description="file:/// URI")):
    """取得單筆影片資料（用於 T3 refreshVideoData enrich 後刷新卡片）"""
    try:
        db_path = get_db_path()
        if not db_path.exists():
            return JSONResponse({"success": False, "error": "video not found"}, status_code=404)

        init_db(db_path)
        repo = VideoRepository(db_path)

        config = load_config()
        configured_dir_uris, path_mappings = get_configured_gallery_dirs(config)

        if not any(is_path_under_dir(path, uri) for uri in configured_dir_uris):
            return JSONResponse({"success": False, "error": "video not found"}, status_code=404)

        v = repo.get_by_path(path)
        if v is None:
            return JSONResponse({"success": False, "error": "video not found"}, status_code=404)

        thumb_enabled = config.get('thumbnail_cache_enabled', False)

        tag_ctx = load_context(db_path)

        # feature/198b：以請求 path 所在版本為頂層（CD-198b-7）——先用列的
        # v.path 反解同資料夾候選列、resolve_work 找整部作品；找不到（極端狀況）
        # → fail-safe 退回單檔序列化，不 500（CD-122-6）。
        probe_cache = {}
        sig_cache = {}

        def probe_of(p):
            if p not in probe_cache:
                probe_cache[p] = repo.get_media_probe_view(p)
            return probe_cache[p]

        def sig_of(p):
            if p not in sig_cache:
                sig_cache[p] = repo.get_cover_sig(p)
            return sig_cache[p]

        from core.source_reachability import source_keys_and_prefixes
        work = resolve_work(repo, path, path_mappings, folder_source_uri=v.path, tier_of=tier_of_from_probe(probe_of))
        if work is None:
            probe = probe_of(v.path)
            item = _serialize_video(v, path_mappings, thumb_enabled, probe=probe, cover_sig=sig_of(v.path))
            item["versions"] = []
            item["borrowed_from"] = ""
            attach_tags_display(item, tag_ctx)
            return JSONResponse({"success": True, "video": item})

        top_index = version_containing(work, path)
        _, prefixes = source_keys_and_prefixes(config.get("gallery", {}))
        if top_index is None:
            top_index = 0
        item = _serialize_work(work, top_index, path_mappings, thumb_enabled, probe_of, prefixes=prefixes, sig_of=sig_of)
        attach_tags_display(item, tag_ctx)
        return JSONResponse({"success": True, "video": item})

    except Exception as e:
        logger.error("取得單筆影片失敗: %s", e)
        return JSONResponse({"success": False, "error": "取得影片資料失敗"}, status_code=500)


@router.delete("/video")
def delete_video(
    path: str = Query(..., description="file:/// URI"),
    sig: Optional[str] = Query(None, description="分組成員指紋（可選）；不符回 409"),
):
    """從收藏移除影片（71-T7，CD-10 / §1.6；feature/122 T4 改整組刪除）。

    只刪 DB row（repo.delete_by_paths，DB-only）+ 砍衍生縮圖 WebP
    （thumbnail_cache.invalidate）。**絕不 unlink 影片檔或原始封面檔。**

    刻意「無 scope guard」：issue #57 要刪的正是已移出 gallery 設定資料夾的
    stale DB row，那些 path 依定義不在任何 configured dir 下，scope guard 會
    擋掉正當用例。未知 path → delete_by_paths rowcount=0，安全 no-op。

    feature/122：合併卡刪除時反解同組全部成員，一次刪除整組 DB 列，並對
    每一個 member 呼叫 thumbnail_cache.invalidate。`deleted` 為本次刪除的列數。
    反解失敗（找不到組、或載入設定時拋例外）→ fail-safe 退回單路徑刪除，不 500。
    注意 try 只包住「反解組」那一段，**不包實際刪除**——DB 真的壞掉仍會照常
    拋出 500，不會偽裝成刪除成功。（路徑運算本身不拋：uri_to_fs_path 對畸形
    輸入是原樣回傳，那條路走的是「反解不到組 → 退回單筆」而非例外。）

    `def`（非 async）→ Starlette threadpool，body 內 DB / unlink 在 worker thread。
    帶 `sig` 時比對當下分組指紋（`_member_sig`，`group is None` 時預期 `"single"`）；不符回 409 `{"deleted": 0, "stale": True}`、不寫 DB、不砍縮圖。
    不進 capabilities（D9）。
    """
    db_path = get_db_path()
    if not db_path.exists():
        return JSONResponse({"deleted": 0})

    init_db(db_path)
    repo = VideoRepository(db_path)

    group = None
    try:
        config = load_config()
        _, path_mappings = get_configured_gallery_dirs(config)
        group = resolve_group(repo, path, path_mappings)
    except Exception:
        logger.warning("delete_video: 分組反解失敗，退回單路徑刪除", exc_info=True)
        group = None

    expected = _member_sig(group) if group is not None else "single"
    if sig and sig != expected:
        return JSONResponse({"deleted": 0, "stale": True}, status_code=409)

    if group is None:
        n = repo.delete_by_paths([path])
        thumbnail_cache.invalidate(path)
    else:
        member_paths = [m.path for m in group.members]
        n = repo.delete_by_paths(member_paths)
        for m in group.members:
            thumbnail_cache.invalidate(m.path)

    return JSONResponse({"deleted": n})


_MANUAL_DETECT_TIMEOUT_S = 5.0  # D2/D9: 前景與背景共用同一個 5 秒定義（CD-152d-1），不是批次上限外的安全網
_MANUAL_DETECT_WALL_BUDGET_S = 5.0
_manual_detect_executor = ThreadPoolExecutor(max_workers=1)
_focal_save_lock = threading.Lock()


def cover_outside_readonly_output_root(ro_owner, cover_uri) -> bool:
    """唯讀來源的封面卻不在它目前的輸出根底下（純函式，零 I/O）。"""
    return ro_owner is not None and bool(cover_uri) and not is_path_under_dir(cover_uri, ro_owner[2])


@router.post("/video/detect-focal")
def detect_video_focal(req: DetectFocalRequest):
    """使用者主動 force-detect 封面焦點預覽（98b-T4 CD-98b-7 / Codex P0；99a-T1a 改純預覽-only）。

    **安全不變式：body `path` 一律當 DB key，絕不當檔案路徑開啟。** 偵測目標是
    `row.cover_path` 反解的封面 fs（非 body path 的影片 URI）。
    - 非 DB path → 404（不開任何檔）。
    - configured-dir scope 外 → 拒（scope 外 force-detect 無意義）。
    - **不寫 DB**（99a-T1a）：純預覽供前端遮罩顯示，唯讀來源亦放行（D4/CD-7——
      偵測本身不寫入，不需要可寫權限）。要存入需另呼叫 `POST /video/save-focal` mutator。
    - row.cover_path 空或檔案不存在 → 固定字串（不崩）。
    - 無臉 → format_focal(None) = '' 回傳（不存）。

    回應（row 找到、in-scope 之後的所有分支：成功偵測 / 封面檔缺失）皆帶
    `cover_path`（row 當下的 DB-key `cover_path`，Codex PR#107 第二輪 P2）：
    前端拿這個值原樣存為 mask session 的 `expected_cover_path`，之後
    `POST /video/save-focal` 存檔時原樣帶回，讓 `update_manual_focal` 的
    compare-and-store 守衛比對「使用者觀察當下」與「存檔當下」的封面是否一致，
    擋掉 rescan/rescrape 換封面卻把舊座標存成新封面 manual 值的 race。
    成功分支另帶 ``reason``（CD-152d-4b 五值：``""`` / ``device_disabled`` /
    ``too_slow_auto_disabled`` / ``too_slow`` / ``failed``），供前端區分提示。
    `def`（非 async）→ threadpool。使用者回應有 5 秒 wall budget（`_MANUAL_DETECT_WALL_BUDGET_S`，
    逾時回 ``still_detecting``：背景那輪還在跑，這裡不記帳——它之後照既有規則記；
    等待時間含排隊與子程序啟動，不能當成「偵測本身太慢」停用）；以下描述的是**背景執行緒**的時間，不是 HTTP 回應會等多久：
    有計時預算的只有兩段：`_MANUAL_DETECT_TIMEOUT_S = 5.0`（偵測階段本身）＋ 最長 10 秒的子程序
    啟動逾時（`_STARTUP_TIMEOUT_S`，寫死在 `core/focal/subprocess_runner.py`，不受本端點傳入的
    `timeout_s` 影響），兩者相加 15 秒是**名義預算**。總 wall time 另外包含兩段**沒有 timeout**
    的等待：取全域 `_slot_lock`（`subprocess_runner.py` 裸 acquire）與 kill 之後的 `child.wait()`
    （已接受的 residual，見 CHANGELOG「封面放在 NAS／網路磁碟上而中途斷線」那條）。
    ⚠️ 停用狀態已於上方端點層短路，不會走到這裡，所以「關掉之後直接進手動」不受鎖排隊影響。
    **不進 capabilities（不揭露）。**
    """
    try:
        db_path = get_db_path()
        if not db_path.exists():
            return JSONResponse({"success": False, "error": "找不到影片"}, status_code=404)

        init_db(db_path)
        repo = VideoRepository(db_path)

        row = repo.get_by_path(req.path)
        if row is None:
            return JSONResponse({"success": False, "error": "找不到影片"}, status_code=404)

        config = load_config()
        configured_dir_uris, path_mappings = get_configured_gallery_dirs(config)

        in_scope = any(is_path_under_dir(row.path, uri) for uri in configured_dir_uris)
        if not in_scope:
            return JSONResponse({"success": False, "error": "此影片不在收藏範圍，無法偵測焦點"}, status_code=403)

        # ★ Codex P0：取 row.cover_path（非 body path）反解封面 fs
        cover_fs = uri_to_local_fs_path(row.cover_path, path_mappings) if row.cover_path else ''
        if not row.cover_path or not os.path.isfile(cover_fs):
            return JSONResponse({"success": False, "error": "找不到封面檔案",
                                 "cover_path": row.cover_path}, status_code=400)

        # 152d-T-D8：停用時在這裡就回，不要進 run_detection ——
        # pre_spawn_check 跑在全域 _slot_lock 裡面（subprocess_runner.py:298→309），
        # 進去等於排隊，而文案承諾的是「直接進手動拖曳」。斷路器的兩處檢查又都排在
        # pre_spawn_check 之前，已停用 + 斷路器已開會回 circuit_open → 前端跳「偵測失敗」。
        # 重用上面那份 config 快照（同一個 request 內取的，BE-CONFIG-05 的新鮮度要求成立）。
        # runner 內的 pre_spawn_check 保留不動，封住「這裡判完之後才被關掉」的窄競態。
        # 152d-T-D9：fail-open，鏡射 runner 內 pre_spawn_check 的既有契約
        # （subprocess_runner.py:309-315）。「config 查詢失敗」與「這台機器算不算得動人臉」
        # 是兩回事——查不到不可以當成停用，更不可以讓整個請求失敗。
        try:
            _focal_disabled = device_state.is_disabled_in(config)
        except Exception:
            logger.warning("focal 停用查詢失敗，fail-open 繼續偵測", exc_info=True)
            _focal_disabled = False
        if _focal_disabled:
            return JSONResponse({
                "success": True,
                "auto_focal": "",
                "cover_path": row.cover_path,
                "reason": "device_disabled",
            })

        decision = {}

        def _on_outcome(o):
            decision["just_disabled"] = device_state.record_manual_outcome(o)

        future = _manual_detect_executor.submit(
            run_detection,
            cover_fs, 0.71, job_key=str(uuid.uuid4()), timeout_s=_MANUAL_DETECT_TIMEOUT_S,
            pre_spawn_check=device_state.is_disabled, on_outcome=_on_outcome,
            external_profile="manual",
        )
        try:
            outcome = future.result(timeout=_MANUAL_DETECT_WALL_BUDGET_S)
        except TimeoutError:
            return JSONResponse({
                "success": True, "auto_focal": "", "cover_path": row.cover_path, "reason": "still_detecting",
            })
        focal = outcome.focal if outcome.kind == "FOUND" else None
        auto_focal = format_focal(focal)          # None → ''，純預覽不寫 DB
        reason = device_state.classify_manual_reason(
            outcome, decision.get("just_disabled", False),
        )
        return JSONResponse({
            "success": True,
            "auto_focal": auto_focal,
            "cover_path": row.cover_path,
            "reason": reason,
        })

    except Exception as e:
        logger.error("偵測焦點失敗: %s", e)
        return JSONResponse({"success": False, "error": "偵測焦點失敗"}, status_code=500)


@router.post("/video/save-focal")
def set_manual_focal(req: ManualFocalRequest):
    """使用者手動存入焦點座標（99a-T1a，CD-2 / spec §3.9-2）。

    body {path, focal}；focal 非合法 "x.xxxx,y.xxxx"（[0,1]x[0,1]，含空字串）格式
    → 400 固定字串，**不碰 DB**（格式驗證先於 scope 檢查，非法輸入不需要多一次
    DB round-trip）。格式合法才進 scope guard：path 不存在 DB → 404；path 不在
    任何 configured dir 下 → 403，DB 皆不變。**不判 readonly**（D4/CD-7：唯讀不擋
    手動存，與 `/detect-focal` 現行為一致——mutator 從一開始就不含 readonly 邏輯）。
    正規化後存（`format_focal(parse_focal(...))`），與 `/detect-focal` 存
    `format_focal(focal)` 的既有慣例一致。原子單一 UPDATE 同時寫 auto_focal +
    crop_mode='manual'（`VideoRepository.update_manual_focal`）。

    body 另帶必填 `expected_cover_path`（Codex PR#107 第二輪 P2）：使用者開遮罩當下
    觀察到的 `cover_path`，原樣帶回與存檔當下的 `row.cover_path` 比對——不符（rescan/
    rescrape 期間換了封面）→ 409，DB 不變，前端應提示使用者重新開啟裁切工具。
    `def`（非 async）→ Starlette threadpool。**不進 capabilities（不揭露）。**

    回應形狀：成功 → `{"success": True, "auto_focal": normalized,
    "poster": {"status": <none|updated|skipped|failed>}}`（200a-T2 接 `refresh_poster`）；
    400／403／404／409 的錯誤回應不帶 `poster` 欄。
    `update_manual_focal`＋海報重裁整段在 module-level `_focal_save_lock` 內
    （單一臨界區：連存兩次結束後 DB `auto_focal` 與海報裁出位置來自同一個請求）。
    唯讀來源的封面若不在輸出根（例如剛改為唯讀尚未重掃），不重裁並回傳 skipped。
    """
    parsed = parse_focal(req.focal)
    if parsed is None:
        return JSONResponse({"success": False, "error": "無效的焦點座標格式"}, status_code=400)

    try:
        db_path = get_db_path()
        if not db_path.exists():
            return JSONResponse({"success": False, "error": "找不到影片"}, status_code=404)

        init_db(db_path)
        repo = VideoRepository(db_path)

        row = repo.get_by_path(req.path)
        if row is None:
            return JSONResponse({"success": False, "error": "找不到影片"}, status_code=404)

        config = load_config()
        configured_dir_uris, path_mappings = get_configured_gallery_dirs(config)

        in_scope = any(is_path_under_dir(row.path, uri) for uri in configured_dir_uris)
        if not in_scope:
            return JSONResponse({"success": False, "error": "此影片不在收藏範圍，無法存入焦點"}, status_code=403)

        normalized = format_focal(parsed)
        external_mode_on = normalize_external_manager((config.get("scraper") or {}).get("external_manager", "off")) in STEM_IMAGE_MODES
        with _focal_save_lock:
            written = repo.update_manual_focal(req.path, normalized, req.expected_cover_path)
            if not written:
                return JSONResponse(
                    {"success": False, "error": "封面已變更，請重新開啟裁切工具再試一次"},
                    status_code=409,
                )
            try:
                ro_owner = resolve_owning_output_root(row.path, config)
                if cover_outside_readonly_output_root(ro_owner, req.expected_cover_path):
                    poster_status = "skipped"
                else:
                    cover_fs = uri_to_local_fs_path(req.expected_cover_path, path_mappings) if req.expected_cover_path else ''
                    poster_status = refresh_poster(cover_fs, normalized, external_mode_on=external_mode_on).status
            except Exception:
                logger.warning("海報重裁失敗（存檔已寫入）", exc_info=True)
                poster_status = "failed"
            return JSONResponse({"success": True, "auto_focal": normalized, "poster": {"status": poster_status}})

    except Exception as e:
        logger.error("存入手動焦點失敗: %s", e)
        return JSONResponse({"success": False, "error": "存入手動焦點失敗"}, status_code=500)


_TITLE_ERROR_MESSAGES = {
    "not_found": "找不到影片",
    "title_empty": "標題不可為空",
    "no_nfo": "找不到 NFO",
    "nfo_ambiguous": "輸出夾有多份 NFO，無法判斷要改哪一份",
    "nfo_link_outside": "這個 NFO 是連到別處的捷徑，不能在這裡改",
    "nfo_unreadable": "NFO 無法讀取或解析",
    "nfo_write_failed": "NFO 寫入失敗",
    "db_write_failed": "資料庫寫入失敗（NFO 已更新，請再試一次）",
    "invalid_path": "檔案路徑格式無效",
}


def _title_fail(code: str) -> dict:
    """寫回失敗一律 HTTP 200 ＋ {success:false, error:<code>, message}。"""
    return {"success": False, "error": code, "message": _TITLE_ERROR_MESSAGES[code]}


def _locate_readonly_nfo(video, path_mappings: dict, output_uri: str):
    return locate_readonly_nfo(video, path_mappings, output_uri)


def _apply_title_writeback(repo, video, req, config: dict, path_mappings: dict) -> dict:
    result = apply_title_writeback(
        repo, video, req.title, req.original_title, config, path_mappings,
    )
    if result["success"]:
        return result
    return _title_fail(result["error"])


def _locked_title_writeback(repo, req) -> dict:
    video = repo.get_by_path(req.file_path)
    if video is None:
        return _title_fail("not_found")
    config = load_config()
    configured_dir_uris, path_mappings = get_configured_gallery_dirs(config)
    if not any(is_path_under_dir(video.path, uri) for uri in configured_dir_uris):
        return _title_fail("not_found")
    return _apply_title_writeback(repo, video, req, config, path_mappings)


@router.post("/video/title")
def write_video_title(req: TitleWritebackRequest):
    """燈箱翻譯／復原：NFO 標題與 DB 同步改寫（先 NFO、後 DB；沒有任何回滾）。

    失敗一律 HTTP 200 ＋ {success:false, error:<code>}。`def`（非 async）→ threadpool。
    端點內不呼叫翻譯；唯讀來源只改輸出夾那份 NFO，來源零寫入。
    """
    try:
        db_path = get_db_path()
        if not db_path.exists():
            return _title_fail("not_found")
        init_db(db_path)
        repo = VideoRepository(db_path)
        # 與背景翻譯寫回（post_ingest）同一把 NFO 鎖：讀列到寫完之間不讓它插進來蓋片名
        with hold_nfo_write():
            return _locked_title_writeback(repo, req)
    except ValueError:
        return _title_fail("invalid_path")
    except Exception as e:
        logger.error("[title-writeback] 未預期錯誤: %s", e)
        return _title_fail("nfo_write_failed")


@router.get("/source-status")
async def get_source_status(recheck: bool = False):
    from core.source_reachability import (
        RECHECK_MIN_INTERVAL_S,
        disk_label,
        get_snapshot,
        schedule_reprobe_if_stale,
        unc_host,
        wait_for_first_probe,
        wait_for_inflight_probe,
    )

    if recheck:
        await schedule_reprobe_if_stale(max_age=RECHECK_MIN_INTERVAL_S)
        await wait_for_inflight_probe()
    else:
        await schedule_reprobe_if_stale()
        await wait_for_first_probe()
    snapshot = get_snapshot()
    out = []
    seen_keys = set()
    for path, status in snapshot.items():
        if status not in ("unreachable", "no_permission"):
            continue
        host = unc_host(path)
        if status == "no_permission":
            display = host if host else path
            key = ("no_permission", display)
        else:
            label = disk_label(path)
            group = host if host else (label if label else path)
            display = group
            key = ("unreachable", group)
        if key in seen_keys:
            if status == "unreachable":
                for item in out:
                    if item["_key"] == key:
                        item["members"].append(path)
                        break
            continue
        seen_keys.add(key)
        item = {"path": path, "display": display, "status": status,
                    "reason": status,
                    "dsm_hint": DSM_PERMISSION_HINT if status == "no_permission" and is_synology() else (LINUX_PERMISSION_HINT if status == "no_permission" and is_headless_server() else None)}
        if status == "no_permission":
            item["members"] = []
        else:
            item["members"] = [path]
        item["_key"] = key
        out.append(item)
    for item in out:
        del item["_key"]
    return out
