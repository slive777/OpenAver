"""整理時目的資料夾已有「同主檔名的另一部」：認是不是同一部、找可沿用的封面（235d CD-1）。

已經有的檔一個都不蓋。`find_shared` 必須在佔位與搬移之前呼叫（搬完夾裡多一部，
「夾裡唯一的圖」就認不出來了，BE-DATA-37／45）；`adopt_cover` 在影片搬成功之後呼叫。
影片搬完之後：`add_shared_tags` 把新來的標籤加進共用 NFO（只加不改），`carry_manual_crop` 抄手動裁切。
`core.organizer`／`core.gallery_scanner` 在函式內匯入（頂層會循環）。
"""

import os
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from core.config import load_config
from core.cover_layout import COVER_EXT, nfo_image_flag, resolve_cover_target
from core.database import VideoRepository
from core.logger import get_logger
from core.nfo_read import nfo_first_text, nfo_text
from core.nfo_updater import parse_nfo, update_nfo_user_tags
from core.nfo_utils import sanitize_nfo_bytes
from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.scrapers.utils import extract_number, normalize_number_impl
from core.video_extensions import is_apple_double

logger = get_logger(__name__)

_GENERIC_COVER_NAMES = ('fanart', 'poster', 'cover', 'folder')


@dataclass
class Shared:
    stem: str                          # 判斷時的目的主幹；最後落腳的主幹不同就不算共用
    others: List[str]                  # 同名的另幾部（依檔名排序）
    same_film: bool
    cover: Optional[str] = None        # 可沿用的封面
    only_image: bool = False           # cover 只靠「夾裡唯一的圖」才認得出來
    provider: str = ''                 # 提供 cover 的那一部
    rows: dict = field(default_factory=dict)
    mappings: dict = field(default_factory=dict)
    kept_nfo: bool = False             # 沿用了目的地原有的 NFO（organize_file 填）


def _is_self(target_dir: str, name: str, file_path: str) -> bool:
    if name != os.path.basename(file_path):
        return False
    try:
        return os.path.samefile(target_dir, os.path.dirname(file_path) or '.')
    except OSError:
        return False


def _list_others(file_path: str, target_path: str, extensions) -> List[str]:
    """目的夾裡同主檔名的另幾部。列不出內容（沒權限、斷線）照拋：不能當成「沒有別部」而去蓋。"""
    target_dir, target_name = os.path.split(target_path)
    stem = os.path.splitext(target_name)[0]
    others = []
    try:
        with os.scandir(target_dir) as entries:
            for entry in sorted(entries, key=lambda e: e.name):
                other_stem, ext = os.path.splitext(entry.name)
                if (ext.lower() not in extensions or ext.lower() == '.nfo' or is_apple_double(entry.name)
                        or entry.name == target_name or not entry.is_file()
                        or _is_self(target_dir, entry.name, file_path)):
                    continue
                # 只差大小寫：同不同名由檔案系統決定
                if other_stem != stem and not (other_stem.casefold() == stem.casefold()
                                               and os.path.exists(os.path.join(target_dir, stem + ext))):
                    continue
                others.append(os.path.join(target_dir, entry.name))
    except FileNotFoundError:
        return []
    return others


def _read_nfo(path: str) -> Optional[ET.Element]:
    try:
        return ET.fromstring(sanitize_nfo_bytes(Path(path).read_bytes()))
    except Exception:  # 沒有或讀不出（含怪編碼的 LookupError／ValueError）都退回片庫列與檔名
        return None


def _read_rows(others: List[str], mappings: dict) -> dict:
    try:
        repo = VideoRepository()
        return {path: repo.get_by_path(to_file_uri(path, mappings)) for path in others}
    except Exception:
        logger.warning("整理：讀同名影片的片庫列失敗", exc_info=True)
        return {}


def _find_cover(shared: Shared, thumb: str) -> Tuple[Optional[str], str]:
    """先看片庫那一列的 cover_path（牆上現在看到的就是這張），再照掃描規則找。"""
    from core.gallery_scanner import VideoScanner

    for path in shared.others:
        row = shared.rows.get(path)
        if row and row.cover_path:
            cover = uri_to_local_fs_path(row.cover_path, shared.mappings)
            if os.path.isfile(cover):
                return cover, path
    scanner = VideoScanner(path_mappings=shared.mappings)
    for path in shared.others:
        cover = scanner.find_cover_image(path, thumb or None)
        if cover:
            return cover, path
    return None, ''


def _is_only_image(cover: str, shared: Shared, thumb: str) -> bool:
    from core.gallery_scanner import VideoScanner

    folder = Path(shared.provider).parent
    path = Path(cover)
    names = (shared.stem, f'{shared.stem}-fanart', f'{shared.stem}-poster',
             Path(shared.provider).stem, *_GENERIC_COVER_NAMES)
    try:
        if path.stem in names and os.path.samefile(path.parent, folder):
            return False
        named = thumb and VideoScanner(path_mappings=shared.mappings)._resolve_thumb_path(thumb, folder)
        return not (named and os.path.samefile(named, cover))
    except OSError:
        return True


def find_shared(file_path: str, target_path: str, extensions, number: str) -> Optional[Shared]:
    """目的資料夾（看磁碟，沒入庫的也算）有沒有同主檔名的另一部；沒有、或目的檔已是別的檔回 None。

    `same_film=False`（番號不同或認不出）時呼叫端回「重複」，什麼都不動。
    """
    if target_path != file_path and os.path.exists(target_path):
        return None  # 目的檔已存在且不是來源自己：照舊走撞名規則
    others = _list_others(file_path, target_path, extensions)
    if not others:
        return None
    stem = os.path.splitext(os.path.basename(target_path))[0]
    mappings = load_config().get('gallery', {}).get('path_mappings', {})
    rows = _read_rows(others, mappings)
    root = _read_nfo(os.path.join(os.path.dirname(target_path), stem + '.nfo'))
    other = ((nfo_first_text(root, ('num', 'id')) if root is not None else '')
             or next((row.number for row in rows.values() if row and row.number), '')
             or next(filter(None, (extract_number(os.path.basename(p)) for p in others)), ''))
    same = bool(other) and normalize_number_impl(other) == normalize_number_impl(number)
    shared = Shared(stem, others, same, rows=rows, mappings=mappings)
    if same:
        thumb = nfo_text(root, 'thumb') if root is not None else ''
        shared.cover, shared.provider = _find_cover(shared, thumb)
        shared.only_image = bool(shared.cover) and _is_only_image(shared.cover, shared, thumb)
    return shared


def nfo_image_args(base_stem: str) -> dict:
    """共用時新寫 NFO 的圖片參數：磁碟上有可指的 .jpg 才寫那種標籤（沿用的舊圖可能是 .png）。"""
    has_poster, has_fanart = (nfo_image_flag(base_stem, tail, False) for tail in ('-poster', '-fanart'))
    plain = os.path.exists(base_stem + COVER_EXT)
    return {'has_poster': has_poster, 'has_fanart': has_fanart,
            'write_poster': has_poster or plain, 'write_fanart': has_fanart or plain}


def _copy_new(src: str, dst: str) -> bool:
    """獨佔建立的複製（不蓋任何既有檔）；失敗刪掉自己建的半截檔。"""
    created = False
    try:
        with open(src, 'rb') as source, open(dst, 'xb') as target:
            created = True
            shutil.copyfileobj(source, target)
        return True
    except OSError as e:
        logger.warning("整理：封面複製失敗，沿用原圖 %s: %s", src, e)
        if created:
            try:
                os.unlink(dst)
            except OSError:
                logger.warning("整理：半截封面刪不掉 %s", dst, exc_info=True)
        return False


def _repoint(shared: Shared, cover: str) -> None:
    """原本那部（與指著同一張舊圖的）片庫列改指正典圖；保留手動裁切（BE-DATA-05／06）。"""
    provider = shared.rows.get(shared.provider)
    old = provider.cover_path if provider else ''
    try:
        repo = VideoRepository()
        uri = to_file_uri(cover, shared.mappings)
        for path, row in shared.rows.items():
            if row and (path == shared.provider or (old and row.cover_path == old)):
                repo.update_cover_path_preserve_focal(row.path, uri, row.cover_path or '')
    except Exception:
        logger.warning("整理：原本那部的封面改指失敗", exc_info=True)


def adopt_cover(shared: Shared, base_stem: str, external_manager: str) -> Optional[str]:
    """回要沿用的封面路徑；None＝沒有可沿用的，照一般流程取得。

    只靠「夾裡唯一的圖」的那種先複製成正典檔名（那裡已經有圖就直接用、不覆蓋），原檔不動。
    """
    from core.organizer import have_image

    if not shared.cover or not shared.only_image:
        return shared.cover
    cover = next(filter(None, (have_image(base_stem + tail) for tail in ('', '-fanart', '-poster'))), None)
    if cover is None:
        stem = os.path.splitext(resolve_cover_target(base_stem, external_manager))[0]
        cover = stem + os.path.splitext(shared.cover)[1].lower()
        if not _copy_new(shared.cover, cover):
            return shared.cover
    _repoint(shared, cover)
    return cover


def add_shared_tags(shared: Shared, nfo_path: Optional[str], newcomer: List[str]) -> bool:
    """新來的標籤加進共用 NFO：原有的一個不少。False＝有標籤沒寫進去（壞掉、唯讀、寫不進、沒有 NFO）。

    呼叫端必須持有 `hold_nfo_write()`（不可重入），讀 NFO 到寫入之間才沒有別人寫標籤。
    沿用的 NFO 只看新來的缺不缺；缺了就連另幾部「只在卡片上」的一起寫（NFO 一變，
    下次更新片庫會用它蓋掉那幾張卡）。這次新產生的 NFO 則一定要含另幾部卡片上的。
    """
    repo = VideoRepository()
    rows = [repo.get_by_path(to_file_uri(path, shared.mappings)) for path in shared.others]
    theirs = [tag for row in rows if row for tag in (row.user_tags or [])]
    _, root = parse_nfo(nfo_path) if nfo_path else (None, None)
    have = set() if root is None else {(el.text or '').strip() for el in root.findall('user_tag')}
    required = newcomer if shared.kept_nfo else [*theirs, *newcomer]
    if all(tag.strip() in have for tag in required if tag.strip()):
        return True
    wanted = list(dict.fromkeys([*theirs, *newcomer]))
    return bool(nfo_path) and update_nfo_user_tags(nfo_path, wanted, keep_except=[])


def carry_manual_crop(shared: Shared, target_file: str) -> None:
    """新卡沿用同一張封面、另一部手動調過裁切 → 抄過來（入庫後呼叫，新列才存在）。"""
    repo = VideoRepository()
    new = repo.get_by_path(to_file_uri(target_file, shared.mappings))
    if not new or not new.cover_path or new.crop_mode == 'manual':
        return
    for path in shared.others:
        row = repo.get_by_path(to_file_uri(path, shared.mappings))
        if row and row.crop_mode == 'manual' and row.cover_path == new.cover_path:
            repo.update_manual_focal(new.path, row.auto_focal, new.cover_path)
            return
