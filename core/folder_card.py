"""core/folder_card.py — 資料夾單卡判斷與劇照同步 helper（TASK-233a-T1）。

供 enricher / scraper router（及後續 T2）共用「影片牆上只有一張卡且有番號」規則。
注意：`VideoScanner` 只准在函式內 import，避免與 `core.organizer` 形成循環匯入。
"""

import errno
import os
from pathlib import Path
from typing import NamedTuple

from core.database import Video
from core.logger import get_logger
from core.multipart_group import folder_uri_prefix
from core.nfo_read import nfo_first_text
from core.nfo_updater import parse_nfo
from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.version_group import group_works, work_key
from core.video_extensions import is_apple_double

logger = get_logger(__name__)


class FolderCheck(NamedTuple):
    ok: bool
    rows: list


def is_single_card(rows, fs_path_of) -> bool:
    if len(rows) <= 1:
        return True
    works = group_works(rows, fs_path_of)
    return len(works) == 1 and work_key(works[0].versions[0], fs_path_of)[0] == "num"


def temp_row(fs_path: str, path_mappings: dict = None) -> Video:
    nfo = Path(fs_path).with_suffix(".nfo")
    nfo_exists = True
    try:
        nfo_mtime = nfo.stat().st_mtime
    except OSError as e:
        if e.errno not in (errno.ENOENT, errno.ENAMETOOLONG):
            raise
        nfo_mtime = 0.0
        nfo_exists = False

    number = ""
    if nfo_exists:
        _, root = parse_nfo(str(nfo))
        if root is not None:
            number = nfo_first_text(root, ("num", "id"))
    if not number:
        from core.gallery_scanner import VideoScanner

        number = VideoScanner().find_num_from_filename(os.path.basename(fs_path))
    return Video(path=to_file_uri(fs_path, path_mappings), number=number, nfo_mtime=nfo_mtime)


def disk_sample_uris(extrafanart_dir, path_mappings: dict = None) -> list:
    from core.gallery_scanner import VideoScanner

    try:
        return [
            to_file_uri(str(p), path_mappings)
            for p in sorted(VideoScanner._iter_extrafanart_images(Path(extrafanart_dir)))
        ]
    except OSError as e:
        logger.warning("掃描 extrafanart 劇照目錄失敗: %s", e)
        return []


def sync_sample_images(repo, rows, uris) -> None:
    if not uris:
        return
    for row in rows:
        try:
            repo.update_sample_images(row.path, uris)
        except Exception as e:
            logger.warning("同步劇照至 %s 失敗: %s", row.path, e)


def check_db_folder(repo, fs_path: str, path_mappings: dict = None) -> FolderCheck:
    prefix = folder_uri_prefix(os.path.dirname(fs_path), path_mappings)
    db_rows = list(repo.get_by_folder_uri_prefix(prefix))
    target_uri = to_file_uri(fs_path, path_mappings)
    if db_rows and not any(r.path == target_uri for r in db_rows) and os.path.exists(fs_path):
        rows_to_check = db_rows + [temp_row(fs_path, path_mappings)]
    else:
        rows_to_check = db_rows

    def fs_path_of(r):
        return uri_to_local_fs_path(r.path, path_mappings)

    return FolderCheck(is_single_card(rows_to_check, fs_path_of), db_rows)


def check_disk_folder(repo, video_path: str, extensions: set, path_mappings: dict = None) -> FolderCheck:
    folder = os.path.dirname(video_path)
    video_name = os.path.basename(video_path)
    with os.scandir(folder) as entries:
        neighbors = [
            entry.path
            for entry in entries
            if entry.name != video_name
            and os.path.splitext(entry.name)[1].lower() in extensions
            and not is_apple_double(entry.name)
            and not entry.is_dir()
        ]
    if not neighbors:
        return FolderCheck(True, [])

    prefix = folder_uri_prefix(folder, path_mappings)
    db_by_path = {r.path: r for r in repo.get_by_folder_uri_prefix(prefix)}

    target_row = temp_row(video_path, path_mappings)
    rows = [target_row]
    members = [db_by_path[target_row.path]] if target_row.path in db_by_path else []
    for path in neighbors:
        row = db_by_path.get(to_file_uri(path, path_mappings))
        rows.append(row if row is not None else temp_row(path, path_mappings))
        if row is not None:
            members.append(row)

    def fs_path_of(r):
        return uri_to_local_fs_path(r.path, path_mappings)

    return FolderCheck(is_single_card(rows, fs_path_of), members)
