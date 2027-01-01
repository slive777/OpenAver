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


def _cover_of(video, path_mappings):
    """回 (cover_path, 本機路徑, 內容雜湊)；沒封面或讀不到 → 雜湊 None。"""
    import hashlib

    from core.path_utils import uri_to_local_fs_path

    cover = video.cover_path
    if not isinstance(cover, str) or not cover:
        return "", "", None
    cover_fs = uri_to_local_fs_path(cover, path_mappings)
    try:
        with open(cover_fs, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
    except (OSError, ValueError):
        digest = None
    return cover, cover_fs, digest


def snapshot_cover(repo, video_uri, path_mappings, target_fs=None) -> dict:
    """寫封面之前呼叫：回 {片庫路徑: (cover_path, 內容雜湊, crop_mode, auto_focal)}。不往外拋。

    target_fs（這次要寫的封面檔）留給找共用封面的其他卡，目前只放自己這列。
    """
    try:
        video = repo.get_by_path(video_uri)
        if video is None:
            return {}
        cover, _, digest = _cover_of(video, path_mappings)
        return {video_uri: (cover, digest, video.crop_mode, video.auto_focal)}
    except Exception:
        logger.warning("換封面前快照失敗: %s", video_uri, exc_info=True)
        return {}


def commit_cover(repo, video_uri, before, path_mappings, *, wrote: bool, old_uri=None, submit_focal=True) -> None:
    """寫入並入庫後呼叫：清縮圖、依封面內容決定裁切、記簽章。不往外拋。

    寫入前後內容都讀得到 → 相同才留手動裁切；寫入前讀不到 → 有寫就回自動。
    換路徑時入庫已清掉的手動值，要留就放回去。裁切那步失敗就不記簽章。
    """
    from core import thumbnail_cache
    from core.focal_trigger import maybe_submit_video_focal

    old_uri = old_uri or video_uri
    keys = {old_uri, video_uri}
    try:
        if wrote:
            for key in keys:
                thumbnail_cache.invalidate(key)  # 先清：下面讀列失敗時牆上也不能停在舊圖
        video = repo.get_by_path(video_uri)
        if video is None:
            return
        cover, cover_fs, digest = _cover_of(video, path_mappings)
        old_cover, old_digest, old_crop, old_focal = before.get(old_uri) or ("", None, "auto", "")
        if not (wrote or old_uri != video_uri or cover != old_cover or digest != old_digest):
            return
        for key in keys:
            thumbnail_cache.invalidate(key)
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
        elif cover and old_crop == "manual" and video.crop_mode != "manual":
            repo.update_manual_focal(video_uri, old_focal, cover)
        sig = read_cover_signature(cover_fs) if cover_fs else None
        if sig:
            repo.set_cover_signature(video_uri, *sig)
    except Exception:
        logger.warning("換封面收尾失敗（不影響寫入結果）: %s", video_uri, exc_info=True)
