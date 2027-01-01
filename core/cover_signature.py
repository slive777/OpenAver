"""core.cover_signature — 封面簽章網址版本記號（200b-T2 CD-200b-4）與「換封面」收尾（235c CD-1）。"""

from core.logger import get_logger

logger = get_logger(__name__)


def cover_version_suffix(sig) -> str:
    """有簽章回 ``&v=<mtime_ns>-<size>``；None／半缺回 ``""``。"""
    if sig is None:
        return ""
    mtime_ns, size = sig
    if mtime_ns is None or size is None:
        return ""
    return f"&v={mtime_ns}-{size}"


def cover_changed(db_sig, live_sig) -> bool:
    return db_sig is not None and live_sig is not None and db_sig != live_sig


def read_cover_signature(cover_fs):
    """讀不到封面時保留未知狀態。"""
    import os

    try:
        st = os.stat(cover_fs)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def apply_cover_change(repo, video_uri, cover_fs, path_mappings) -> None:
    """失效縮圖，僅重設自動裁切。"""
    from core import thumbnail_cache
    from core.focal_trigger import schedule_focal_after_cover_write

    thumbnail_cache.invalidate(video_uri)
    video = repo.get_by_path(video_uri)
    if video is None:
        return
    if video.crop_mode == 'auto':
        schedule_focal_after_cover_write(
            repo, video_uri, video.number, video.maker, cover_fs, path_mappings,
        )


def _cover_of(video, path_mappings, digests):
    """回 (cover_path, 本機路徑, 內容雜湊)；沒封面或讀不到 → 雜湊 None。

    digests＝{本機路徑: 雜湊}，多卡共用一張封面時只讀一次；不可跨快照與收尾（檔案會被改寫）。
    """
    import hashlib

    from core.path_utils import uri_to_local_fs_path

    cover = video.cover_path
    if not isinstance(cover, str) or not cover:
        return "", "", None
    cover_fs = uri_to_local_fs_path(cover, path_mappings)
    if cover_fs not in digests:
        try:
            with open(cover_fs, "rb") as f:
                digests[cover_fs] = hashlib.sha256(f.read()).hexdigest()
        except (OSError, ValueError):
            digests[cover_fs] = None
    return cover, cover_fs, digests[cover_fs]


def snapshot_cover(repo, video_uri, path_mappings, target_fs=None) -> dict:
    """寫封面之前呼叫：回 {片庫路徑: (cover_path, 內容雜湊, crop_mode, auto_focal)}。不往外拋。

    除了自己這列，也放封面指到「它現在那張」或 target_fs（這次要寫的封面檔）的其他卡。
    """
    from core.path_utils import to_file_uri

    try:
        video = repo.get_by_path(video_uri)
        covers = [video.cover_path] if video is not None else []
        if target_fs:
            covers.append(to_file_uri(target_fs, path_mappings))
        covers = [c for c in covers if isinstance(c, str) and c]
        rows = {} if video is None else {video_uri: video}
        if covers:
            for other in repo.get_by_cover_paths(covers):
                rows.setdefault(other.path, other)
        before, digests = {}, {}
        for path, row in rows.items():
            cover, _, digest = _cover_of(row, path_mappings, digests)
            before[path] = (cover, digest, row.crop_mode, row.auto_focal)
        return before
    except Exception:
        logger.warning("換封面前快照失敗: %s", video_uri, exc_info=True)
        return {}


def drop_thumbs(keys) -> bool:
    """逐張清，一張清不掉不影響其他張。回有沒有全部清掉。"""
    from core import thumbnail_cache

    cleared = True
    for key in keys:
        try:
            thumbnail_cache.invalidate(key)
        except Exception:
            cleared = False
            logger.warning("清縮圖失敗: %s", key, exc_info=True)
    return cleared


def commit_cover(repo, video_uri, before, path_mappings, *, wrote: bool, old_uri=None, submit_focal=True) -> bool:
    """寫入並入庫後呼叫：清縮圖、依封面內容決定裁切、記簽章；快照裡共用封面的其他卡一起做。不往外拋。

    寫入前後內容都讀得到 → 相同才留手動裁切；寫入前讀不到 → 有寫就回自動。
    換路徑時入庫已清掉的手動值，要留就放回去。裁切那步失敗就不記簽章。
    submit_focal 只管自己這張卡；其他卡一律照自己的番號片商排對焦。回自己這張卡有沒有動到。
    """
    old_uri = old_uri or video_uri
    keys = {old_uri, video_uri}
    if wrote:
        drop_thumbs(keys)  # 先清：下面讀列失敗時牆上也不能停在舊圖
    rows = [(video_uri, old_uri, wrote, submit_focal)]
    rows += [(path, path, False, True) for path in before if path not in keys]
    digests, touched = {}, False  # digests 是收尾自己的一份，不沿用快照的
    for uri, before_uri, force, submit in rows:
        try:
            done = _commit_row(repo, uri, before_uri, before, path_mappings, digests, wrote=wrote, force=force, submit_focal=submit)
            touched = touched or (done and uri == video_uri)
        except Exception:
            logger.warning("換封面收尾失敗（不影響寫入結果）: %s", uri, exc_info=True)
    return touched


def _commit_row(repo, video_uri, old_uri, before, path_mappings, digests, *, wrote, force, submit_focal) -> bool:
    """一張卡的收尾；force＝路徑與內容沒變也要做（自己這張、這次有寫封面）。"""
    from core.focal_trigger import maybe_submit_video_focal

    video = repo.get_by_path(video_uri)
    if video is None:
        return False
    cover, cover_fs, digest = _cover_of(video, path_mappings, digests)
    old_cover, old_digest, old_crop, old_focal = before.get(old_uri) or ("", None, "auto", "")
    if not (force or old_uri != video_uri or cover != old_cover or digest != old_digest):
        return False
    cleared = drop_thumbs({old_uri, video_uri})
    if old_digest is None:
        keep = not wrote
    else:
        keep = digest is None or digest == old_digest
    if not keep:
        repo.reset_focal_to_auto(video_uri)
        if submit_focal:
            maybe_submit_video_focal(
                video.number, video.maker, video_uri, cover_fs, cover_path_uri=cover,
            )
    elif cover and old_crop == "manual":
        if video.crop_mode != "manual":
            repo.update_manual_focal(video_uri, old_focal, cover)
        if force:  # 這次重寫過圖，-poster 已經被自動裁過：照手動的位置裁回來
            _recrop_poster(cover_fs, old_focal if video.crop_mode != "manual" else video.auto_focal)
    elif submit_focal and cover and video.crop_mode == "auto" and not video.auto_focal:
        # 圖沒變但換了檔名：入庫清掉了自動對焦點，補排一次
        maybe_submit_video_focal(video.number, video.maker, video_uri, cover_fs, cover_path_uri=cover)
    sig = read_cover_signature(cover_fs) if cover_fs else None
    if sig:
        # 舊縮圖沒清掉：記一個不可能的簽章，更新片庫一比就不同、會再清一次；大圖網址也照樣換
        repo.set_cover_signature(video_uri, *(sig if cleared else (0, 0)))
    return True


def _recrop_poster(cover_fs, focal) -> None:
    """媒體伺服器模式才有 -poster；沒有那個檔或沒開就什麼都不做。"""
    from core.config import STEM_IMAGE_MODES, load_config, normalize_external_manager
    from core.poster_refresh import refresh_poster

    manager = normalize_external_manager((load_config().get("scraper") or {}).get("external_manager", "off"))
    refresh_poster(cover_fs, focal, external_mode_on=manager in STEM_IMAGE_MODES)
