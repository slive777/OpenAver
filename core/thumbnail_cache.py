"""縮圖快取核心邏輯（feature/71 T1，純函式模組）。

以「影片路徑 URI」為 key、扁平 hash 分桶（thumb/<h[:2]>/<h>.webp）、原子寫的
本地 WebP 縮圖快取。對齊 spec-71 D1/D2/D5/D6/D7/D12、plan-71 CD-1/CD-2/CD-3。

設計約束：
- 純函式，無 class。
- 不 import web、不 import config（保持 core 不反向依賴，CD-1）。
- 路徑轉換不疊：URI→fs 一步用 uri_to_fs_path。
- generate 失敗（損圖/讀取/save 失敗）→ logger.warning 後回 False，不拋例外（D6）。
"""
import hashlib
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps

from core.atomic_write import atomic_write
from core.database import get_db_path
from core.logger import get_logger

logger = get_logger(__name__)

# per-thumb-path 鎖註冊表（Codex round-2 P1 修法 A）。
# 讓 generate（讀 cover + 原子寫 thumb）與 invalidate（unlink）對「同一 thumb path」
# 互斥序列化，關閉「enrich 原地覆寫同一 cover.jpg → generate serve 舊內容、stale thumb
# 殘留」的競態。鎖 key = str(thumb_file_for(uri))，generate 的 dst 與 invalidate 的 tf
# 對同一 video_path_uri 必是同一 Path → str 相同 → 同一把鎖。
_thumb_locks: dict = {}              # str(thumb_path) -> threading.Lock
_thumb_locks_guard = threading.Lock()


def _lock_for_thumb(dst) -> threading.Lock:
    """取得 thumb path 對應的鎖（缺則建）。key 用 str(dst) 確保跨 generate/invalidate 一致。"""
    key = str(dst)
    with _thumb_locks_guard:
        lk = _thumb_locks.get(key)
        if lk is None:
            lk = threading.Lock()
            _thumb_locks[key] = lk
        return lk

# 縮圖參數（CD-3 / D2，集中為模組常數供日後調參）
THUMB_WIDTH = 400      # 目標寬度（px）
THUMB_QUALITY = 80     # WebP quality
THUMB_METHOD = 4       # WebP method（壓縮努力）


def _thumb_dir() -> Path:
    """縮圖快取根目錄（= output/thumb/，CD-2/D1）。不負責建檔。"""
    return get_db_path().parent / "thumb"


def thumb_file_for(video_path_uri: str) -> Path:
    """以 video path URI 為 key 推導縮圖檔路徑（純路徑推導，無 I/O）。

    h = sha1(video_path_uri).hexdigest()；回 thumb/<h[:2]>/<h>.webp（D5/D12/CD-2）。
    呼叫端負責傳規範 file URI（web 層用 v.path，DB 已是 file URI）。
    """
    h = hashlib.sha1(video_path_uri.encode("utf-8")).hexdigest()
    return _thumb_dir() / h[:2] / f"{h}.webp"


def generate(cover_fs_path: str, dst: Path) -> bool:
    """從封面 fs path 產出寬 THUMB_WIDTH 的 WebP 縮圖，原子寫到 dst。

    成功回 True；損圖/讀取失敗/save 失敗 → logger.warning 後回 False（不拋，D6）。
    原子寫委派 core.atomic_write.atomic_write()（TASK-113d-T1 起的單一所有權）。
    本函式保留的部分：per-thumb 鎖、`dst.parent` 的 mkdir、以及「任何失敗一律
    logger.warning 後回 False」的失敗語意——primitive 只負責原子換檔本體，
    失敗時把原例外往上拋，由下面的 except 轉成 False。
    """
    # 整個「讀 cover → 處理 → 原子寫」包進 per-thumb 鎖內，與 invalidate 的 unlink
    # 序列化（Codex round-2 P1 修法 A）。失敗回 False 的語義不變，只是被鎖包住。
    with _lock_for_thumb(dst):
        try:
            with Image.open(cover_fs_path) as img:
                img = img.convert("RGB")  # 去 alpha/CMYK，WebP 友善
                # 等比縮到寬 THUMB_WIDTH；原圖更窄則不放大
                if img.width > THUMB_WIDTH:
                    new_h = max(1, round(img.height * THUMB_WIDTH / img.width))
                    img = img.resize((THUMB_WIDTH, new_h), Image.LANCZOS)

                dst.parent.mkdir(parents=True, exist_ok=True)
                with atomic_write(dst) as f:
                    img.save(f, "WEBP", quality=THUMB_QUALITY, method=THUMB_METHOD)
            return True
        except Exception as e:
            logger.warning("thumbnail generate failed: cover=%s err=%s", cover_fs_path, e)
            return False


def get_or_create(video_path_uri: str, cover_fs_path: str) -> Optional[Path]:
    """lazy on-miss：thumb 已存在→直接回（hit，零生成）；否則 generate。

    成功回 Path、失敗回 None（web serve miss 路徑用，spec 2.A.8）。
    """
    tf = thumb_file_for(video_path_uri)
    if tf.exists():
        return tf
    if generate(cover_fs_path, tf):
        return tf
    return None


def invalidate(video_path_uri: str) -> None:
    """砍掉某影片的縮圖（缺檔 no-op，不拋）。下次進畫面時重生（CD-9/CD-11）。

    unlink 包在 per-thumb 鎖內，與 generate 的「讀 cover + 寫 thumb」序列化
    （Codex round-2 P1 修法 A）。tf 與 generate 的 dst 對同 uri 是同一 Path → 同一把鎖。

    Windows 上檔案剛好被開著（瀏覽器正在載、防毒掃描）就刪不掉：稍等再試，還是不行才拋。
    """
    tf = thumb_file_for(video_path_uri)
    for wait in (0.05, 0.1, 0.2, None):
        try:
            with _lock_for_thumb(tf):
                tf.unlink(missing_ok=True)
            return
        except PermissionError:
            if wait is None:
                raise
        time.sleep(wait)


def clear_all() -> None:
    """清空整個縮圖快取目錄（缺目錄 no-op，CD-11）。"""
    shutil.rmtree(_thumb_dir(), ignore_errors=True)


_actress_locks: dict = {}
_actress_locks_guard = threading.Lock()


def _actress_digest(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()


def _actress_lock(digest: str) -> threading.Lock:
    with _actress_locks_guard:
        return _actress_locks.setdefault(digest, threading.Lock())


def actress_thumb_file_for(name: str, stamp: str) -> Path:
    """依姓名及原圖指紋推導女優縮圖路徑。"""
    digest = _actress_digest(name)
    return _thumb_dir() / "actress" / digest[:2] / f"{digest}-{stamp}.webp"


def generate_actress_thumb(photo_path, dst: Path) -> bool:
    """轉正並縮小照片，原子寫入 WebP。"""
    try:
        with Image.open(photo_path) as src:
            img = ImageOps.exif_transpose(src).convert("RGB")
            if img.width > THUMB_WIDTH:
                img = img.resize((THUMB_WIDTH, max(1, round(img.height * THUMB_WIDTH / img.width))), Image.LANCZOS)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with atomic_write(dst) as f:
                img.save(f, "WEBP", quality=THUMB_QUALITY, method=THUMB_METHOD)
        return True
    except Exception as exc:
        logger.warning("actress thumbnail generate failed: photo=%s err=%s", photo_path, exc)
        return False


def _remove_actress_stamps(digest: str, keep: Optional[Path]) -> None:
    for old in (_thumb_dir() / "actress" / digest[:2]).glob(f"{digest}-*.webp"):
        if old != keep:
            try:
                old.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("actress thumbnail cleanup failed: path=%s err=%s", old, exc)


def get_or_create_actress_thumb(name: str, photo_path, stamp: str, *, enabled_check=None) -> Optional[Path]:
    """取得或產生縮圖，並在寫入後確認快取仍啟用。"""
    digest = _actress_digest(name)
    with _actress_lock(digest):
        dst = actress_thumb_file_for(name, stamp)
        if dst.exists():
            return dst
        if not generate_actress_thumb(photo_path, dst):
            return None
        _remove_actress_stamps(digest, dst)
        if enabled_check is not None and not enabled_check():
            dst.unlink(missing_ok=True)
            return None
        return dst


def invalidate_actress(name: str) -> None:
    """刪除指定女優所有縮圖，不建立目錄。"""
    digest = _actress_digest(name)
    with _actress_lock(digest):
        _remove_actress_stamps(digest, None)
