"""
actress_photo.py — 女優照片下載 / 儲存 / 讀取 / 刪除 / 影片封面 crop
"""
import io
import os
import threading
import requests
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from collections import OrderedDict

from core.atomic_write import atomic_write
from core.data_root import get_data_root
from core.database.version_tracker import bump_showcase_revision
from core.image_host_policy import download_hosts_for
from core.logger import get_logger
from core.proxy_policy import proxy_kwargs
from core.organizer import sanitize_filename

logger = get_logger(__name__)

# 照片存放目錄（import 時由 resolver 導出一次；可被 monkeypatch 覆寫）
GFRIENDS_DIR: Path = get_data_root() / "Gfriends"

# HTTP 請求基本 headers
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

# Content-Type → 副檔名對應表
CONTENT_TYPE_MAP: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/png": ".png",
    "image/gif": ".gif",
}

# photo_source → Referer 對應表
REFERER_MAP: dict[str, str] = {
    "graphis": "https://www.graphis.ne.jp/",
    "gfriends": "https://github.com/gfriends/gfriends",
    "wiki": "https://ja.wikipedia.org/",
    "xcity": "https://xcity.jp/",
}


def validate_photo_url(photo_url: str, photo_source: str) -> bool:
    """
    驗證 photo_url 是否符合來源白名單（SSRF 防禦）。
    scheme 必須是 http/https，host 必須在對應 source 的白名單內。

    公開（原為 `_validate_photo_url`，TASK-100a Codex P2 改公開）：純函式、零
    side effect、不做任何 I/O，故 `set_actress_photo` 路由可以在 CD-4 清焦點
    **之前**先呼叫它擋掉注定失敗的請求——不清白清（見該處註解）。
    """
    try:
        parsed = urlparse(photo_url)
    except Exception as e:
        logger.debug("[actress_photo] urlparse 失敗 url=%s err=%s", photo_url, e)
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    allowed = download_hosts_for(photo_source)
    return parsed.hostname in allowed


def download_actress_photo(
    name: str,
    photo_url: str,
    photo_source: str,
    *,
    only_if_missing: bool = False,
) -> bool:
    """
    下載女優照片並儲存到 GFRIENDS_DIR。

    Args:
        name: 女優姓名（會經 sanitize_filename 處理）
        photo_url: 照片 URL
        photo_source: 來源識別碼，用於設定 Referer header
        only_if_missing: True 時，下載成功後寫入前重查本地；已有照片則不寫不刪

    Returns:
        True 表示成功，False 表示任何失敗
    """
    if not photo_url:
        return False

    if not validate_photo_url(photo_url, photo_source):
        logger.warning("[actress_photo] URL 不在白名單 source=%s url=%s", photo_source, photo_url)
        return False

    safe_name = sanitize_filename(name)
    GFRIENDS_DIR.mkdir(parents=True, exist_ok=True)

    # 推斷初始副檔名（從 URL fallback，download 後再依 Content-Type 修正）
    url_path = photo_url.split("?")[0]
    url_suffix = Path(url_path).suffix.lower()
    ext = url_suffix if url_suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"} else ".jpg"
    if ext == ".jpeg":
        ext = ".jpg"

    final_path = GFRIENDS_DIR / f"{safe_name}{ext}"

    try:
        headers = _HEADERS.copy()
        referer = REFERER_MAP.get(photo_source, "")
        if referer:
            headers["Referer"] = referer

        # 1. 下載到 tmp
        # SSRF guard: 不跟隨 redirect（CD-113c-7）。白名單只驗原始 URL，
        # 若對方 30x 到內網，跟隨會繞過驗證。照抄 core/metatube/client.py。
        resp = requests.get(
            photo_url, headers=headers, timeout=15, allow_redirects=False,
            **proxy_kwargs('actress'),
        )

        # 3xx 獨立分支：記 host-only log 後 return False，不走下方帶完整 URL 的失敗 log
        if 300 <= resp.status_code < 400:
            location = resp.headers.get("Location", "")
            try:
                loc_host = urlparse(location).hostname or "<unparseable>"
            except Exception:
                loc_host = "<unparseable>"
            req_host = urlparse(photo_url).hostname or ""
            logger.warning(
                "[actress_photo] 拒絕 3xx: host=%s status=%s location_host=%s",
                req_host, resp.status_code, loc_host,
            )
            return False

        if resp.status_code != 200:
            logger.warning("[actress_photo] 下載失敗，HTTP %s：%s", resp.status_code, photo_url)
            return False

        # 2. 依 Content-Type 確定副檔名
        content_type = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if not content_type.startswith("image/"):
            logger.warning("[actress_photo] 非圖片 Content-Type=%s", content_type)
            return False
        ct_ext = CONTENT_TYPE_MAP.get(content_type)
        if ct_ext:
            ext = ct_ext
            if ext == ".jpeg":
                ext = ".jpg"
            final_path = GFRIENDS_DIR / f"{safe_name}{ext}"

        # 背景補資料路徑：下載途中使用者可能已選／上傳照片。寫入前重查，
        # 已有本地檔則不覆蓋、不清其他副檔名（PR#319 Codex P2）。
        if only_if_missing and get_local_photo_path(name) is not None:
            logger.info(
                "[actress_photo] only_if_missing：已有本地照片，略過寫入 name=%s",
                name,
            )
            return False

        # 3-4. 原子寫入委派 core.atomic_write（TASK-113d-T2）。mkstemp 唯一命名取代
        # 原本固定的 `.{safe}{ext}.download.tmp`：固定檔名讓同一位女優的兩個下載請求
        # 寫同一個 temp 檔互撞（CD-113d-4）。temp 的清理也一併交給 primitive——原本
        # 的 `finally: if tmp.exists(): unlink()` 因此整段移除，語意等價（成功路徑上
        # temp 已被 replace 搬走，那個 finally 永遠是 no-op）。
        with atomic_write(final_path, suffix=ext) as f:
            f.write(resp.content)

        # 5. 🔴 replace 成功「之後」才刪其他副檔名的舊檔（final_path 除外）。
        # 順序是承重的（spec-100 §3.3 + Codex P1）：原本是「先刪舊檔 → os.replace」，
        # 若 replace 拋例外，舊檔已經沒了、temp 又被清掉 → **新舊照片全部消失**，
        # 違反 §3.3 失敗矩陣「寫檔失敗仍保留舊圖、最壞只退回置中裁」的硬保證。
        # 這不是理論上的極端 case：Windows 上防毒即時掃描／檔案總管縮圖快取持有
        # final_path 的 handle 就會讓 os.replace 拋 PermissionError，而 Windows 桌面
        # 版正是本專案的主力使用族群。
        # 同型 bug 已於 TASK-100a-T2 在 web/routers/actress.py 的 _write_actress_photo
        # 修掉（見該處 :538-547 註解），此處是被漏掉的雙胞胎。
        # 成功路徑行為不變（最終同樣只留 final_path 一個檔），兩個 caller
        # （add_favorite / set_actress_photo）皆不受影響。
        for old in GFRIENDS_DIR.glob(f"{safe_name}.*"):
            if old == final_path:
                continue
            try:
                old.unlink()
            except Exception as e:
                logger.warning(
                    "[actress_photo] 刪除舊檔失敗 path=%s err=%s",
                    old, e,
                )

        logger.info("[actress_photo] 下載完成：%s", final_path)
        # 純檔案 I/O，不經過 DB commit → 不會自動 bump revision（PR#207 Codex P2）。
        # 手動 bump，讓依賴 get_showcase_revision() 的 ETag（如 insights.py hasPhoto）
        # 對得上這次落地的照片檔。
        bump_showcase_revision()
        return True

    except Exception as e:
        logger.warning("[actress_photo] 下載例外 (%s): %s", name, e)
        return False


def get_local_photo_path(name: str) -> Optional[Path]:
    """
    取得女優本地照片路徑。

    正常情況 `{safe}.*` 只會有一個檔（寫入端 os.replace 後即清掉其他副檔名的殘檔）。
    但清舊檔可能失敗（Windows 縮圖快取／防毒鎖住舊檔 → PermissionError → 寫入端
    warn-and-continue，見 download_actress_photo 的清舊檔迴圈與 web/routers/actress.py
    的 _write_actress_photo）
    ⇒ 目錄同時存在新舊兩個 `{safe}.*`。

    🔴 PR#108 Codex 三審 P2：此時**不可**回 `matches[0]`。`Path.glob` 不排序、回的是
    `os.scandir` 順序，而 NTFS 目錄項是名稱序 B-tree ⇒ Windows 上必為字母序
    （`.gif` < `.jpg` < `.png` < `.webp`）。實測：上傳 PNG 蓋住被鎖的舊 `.jpg`，
    NTFS 20/20 全部解析到**舊 .jpg**（ext4 為 name-hash 序、約 10/20，這正是本 bug
    在 dev/CI 上不會現形的原因）。後果不是暫時性 glitch：回應 URL 是 name-based
    （`/photo/{name}?v=...`，不帶路徑）⇒ 每次 GET 都重新 glob ⇒ 舊圖 bytes 被貼上
    新圖的 `?v=` 指紋讓瀏覽器長期快取，且 detect_focal 會對著舊圖跑偵測。

    取 mtime 最新者＝剛 os.replace 落地的那個（os.replace 保留 temp 檔的 inode 與
    mtime，故新檔的 mtime 必為較新）。次鍵 `p.name` 只讓平手時的結果**確定**（不是
    「解對」——平手時挑的是字母序較後者，仍可能挑到舊檔）；實務上殘檔比新檔老數秒
    到數天，平手在本 bug 情境幾乎不可能（FAT32/exFAT 2s 粒度才有現實機會）。
    單檔（正常路徑）走 fast-path，零 stat 成本、行為與舊版 `matches[0]` 完全一致。

    Returns:
        找到回 Path，不存在回 None
    """
    safe_name = sanitize_filename(name)
    matches = list(GFRIENDS_DIR.glob(f"{safe_name}.*"))
    if len(matches) <= 1:
        return matches[0] if matches else None

    def _freshness(p: Path):
        # 殘檔可能在 glob 與 stat 之間被清掉（良性 TOCTOU）：排到最後，不讓它贏。
        # -inf 而非 -1：st_mtime_ns 對 1970 前的檔案是負值，用 -1 會讓真實檔輸給幽靈檔
        try:
            return (p.stat().st_mtime_ns, p.name)
        except OSError:
            return (float("-inf"), p.name)

    return max(matches, key=_freshness)


def scan_local_photos() -> dict[str, tuple[Path, int, int]]:
    """單次掃描照片目錄，以時間及檔名選出各姓名最新照片。"""
    photos = {}
    try:
        with os.scandir(GFRIENDS_DIR) as entries:
            for entry in entries:
                try:
                    path = Path(entry.path)
                    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp", ".gif"} or not entry.is_file():
                        continue
                    st = entry.stat()
                    previous = photos.get(path.stem)
                    if previous is None or (st.st_mtime_ns, entry.name) > (previous[1], previous[0].name):
                        photos[path.stem] = (path, st.st_mtime_ns, st.st_size)
                except OSError:
                    logger.warning("actress photo scan entry failed: %s", entry.name, exc_info=True)
    except FileNotFoundError:
        return {}
    return photos



def _glob_case_insensitive() -> bool:
    """判斷 glob 的大小寫行為，供查找與測試使用。"""
    return os.path.normcase("Aa") != "Aa"


def lookup_scanned_photo(photos: dict, name: str):
    """依女優名查掃描結果；必要時依大小寫不敏感的 glob 規則查找。"""
    safe = sanitize_filename(name)
    if safe in photos:
        return photos[safe]
    if not _glob_case_insensitive():
        return None
    hits = [v for k, v in photos.items() if k.lower() == safe.lower()]
    if not hits:
        return None
    return max(hits, key=lambda v: (v[1], v[0].name))


def delete_local_photo(name: str) -> bool:
    """
    刪除女優的本地照片（idempotent）。

    Returns:
        True（含無檔案可刪），exception 時回 False
    """
    try:
        safe_name = sanitize_filename(name)
        deleted_any = False
        for file in GFRIENDS_DIR.glob(f"{safe_name}.*"):
            file.unlink()
            deleted_any = True
        if deleted_any:
            # 同上：純檔案 I/O，手動 bump 讓 ETag 對得上刪除後的檔案狀態（PR#207
            # Codex P2）。只在真的刪到東西時才 bump——無檔可刪的 idempotent no-op
            # 不算「變動」，不必多耗一次 ETag 失效。
            bump_showcase_revision()
        return True
    except Exception as e:
        logger.warning(f"[actress_photo] 刪除失敗 ({name}): {e}")
        return False


# ---------------------------------------------------------------------------
# TASK-220-T3b：換主名／合併用照片 staging（CD-220-7）
# ---------------------------------------------------------------------------

def _is_same_photo_file(src_name: str, dst_name: str) -> bool:
    """同檔＝sanitize 相同，或只差大小寫且 samefile 成立（CD-220-7 (e)）。"""
    src_safe = sanitize_filename(src_name)
    dst_safe = sanitize_filename(dst_name)
    if src_safe == dst_safe:
        return True
    if src_safe.casefold() != dst_safe.casefold():
        return False
    src = get_local_photo_path(src_name)
    if src is None or not src.exists():
        return False
    dst = get_local_photo_path(dst_name)
    if dst is not None and dst.exists():
        try:
            return os.path.samefile(src, dst)
        except OSError:
            return False
    # 目的拼字尚未被 case-sensitive glob 命中：掃目錄找 casefold 相同的既有檔
    gdir = GFRIENDS_DIR
    if not gdir.exists():
        return False
    for entry in gdir.iterdir():
        if not entry.is_file():
            continue
        if entry.stem.casefold() != dst_safe.casefold():
            continue
        try:
            return os.path.samefile(src, entry)
        except OSError:
            return False
    return False


def stage_photo(src_name: str, dst_name: str) -> dict:
    """在 DB 提交前把 src_name 的照片備到 dst_name（先複製／同檔改名）。

    回傳 dict：
      same_file, src_path, dst_path, keep_path, created(list), renamed_from
    GFRIENDS_DIR 於呼叫時讀取（BE-TEST-38/39）。
    """
    from core.atomic_write import atomic_move

    result = {
        "same_file": False,
        "src_path": None,
        "dst_path": None,
        "keep_path": None,
        "created": [],
        "renamed_from": None,
    }
    src_path = get_local_photo_path(src_name)
    result["src_path"] = src_path
    if src_path is None:
        return result

    same_file = _is_same_photo_file(src_name, dst_name)
    result["same_file"] = same_file
    dst_safe = sanitize_filename(dst_name)
    gdir = GFRIENDS_DIR
    gdir.mkdir(parents=True, exist_ok=True)

    if same_file:
        if src_path.stem != dst_safe:
            new_path = src_path.with_name(dst_safe + src_path.suffix)
            atomic_move(src_path, new_path)
            result["renamed_from"] = src_path
            result["dst_path"] = new_path
            result["keep_path"] = new_path
        else:
            result["dst_path"] = src_path
            result["keep_path"] = src_path
        return result

    dest = gdir / f"{dst_safe}{src_path.suffix}"
    data = src_path.read_bytes()
    try:
        st = src_path.stat()
        atime_ns, mtime_ns = st.st_atime_ns, st.st_mtime_ns
    except OSError:
        atime_ns = mtime_ns = None

    with atomic_write(dest, suffix=src_path.suffix) as f:
        f.write(data)
    result["created"].append(dest)
    result["dst_path"] = dest

    if mtime_ns is not None:
        try:
            os.utime(dest, ns=(atime_ns, mtime_ns))
        except OSError as e:
            logger.warning("[actress_photo] stage_photo utime 失敗 path=%s err=%s", dest, e)

    for old in gdir.glob(f"{dst_safe}.*"):
        if old == dest:
            continue
        try:
            old.unlink()
        except OSError as e:
            logger.warning("[actress_photo] stage_photo 清副檔名失敗 path=%s err=%s", old, e)

    return result


def discard_photo(name: str, keep=None) -> None:
    """提交後刪除 name 底下的照片；keep（Path）指定要保留的那一份。

    刪除失敗只 log，不拋（CD-220-7 (f)）。GFRIENDS_DIR 於呼叫時讀取。
    """
    keep_path = Path(keep) if keep is not None else None
    safe_name = sanitize_filename(name)
    gdir = GFRIENDS_DIR
    if not gdir.exists():
        return
    for path in list(gdir.glob(f"{safe_name}.*")):
        if keep_path is not None and path == keep_path:
            continue
        try:
            path.unlink()
        except Exception as e:
            logger.warning(
                "[actress_photo] discard_photo 刪除失敗 path=%s err=%s", path, e,
            )


# ---------------------------------------------------------------------------
# 影片封面 Crop cache（進程生命期 in-memory LRU cache）
# key = (cover_path_str, mtime_float, crop_spec_str) → bytes
# 包含 mtime 確保 enrich 重生同路徑封面後不會取到 stale bytes
# ---------------------------------------------------------------------------

_CROP_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()
_CROP_CACHE_MAXSIZE = 256
_CROP_CACHE_LOCK = threading.Lock()


def _cache_get(key: tuple) -> Optional[bytes]:
    """LRU get：命中時將該 entry 搬到末端（最近使用）。thread-safe。"""
    with _CROP_CACHE_LOCK:
        if key in _CROP_CACHE:
            _CROP_CACHE.move_to_end(key)
            return _CROP_CACHE[key]
        return None


def _cache_put(key: tuple, value: bytes) -> None:
    """LRU put：寫入 entry，超過 maxsize 時 evict 最舊的 entry。thread-safe。"""
    with _CROP_CACHE_LOCK:
        _CROP_CACHE[key] = value
        _CROP_CACHE.move_to_end(key)
        while len(_CROP_CACHE) > _CROP_CACHE_MAXSIZE:
            _CROP_CACHE.popitem(last=False)


_AUTO = object()  # crop_video_cover focal 哨兵：由內部問人臉端點


def _auto_focal(cover_path: str) -> Optional[tuple]:
    """端點臉心；外部未啟用／沒臉／掛掉／任何例外 → None（固定裁法）。"""
    try:
        from core.ai_services import faces_detect
        return faces_detect.detect_focal_only(cover_path, 0.75, "sync")
    except Exception:
        return None


def crop_video_cover(cover_path: str, crop_spec: str = "v1", *, focal=_AUTO) -> Optional[bytes]:
    """
    從影片封面圖裁切出女優人像，回傳 JPEG bytes。

    spec v1 裁切規格：
        x: 右半部（50% ~ 100%）
        y: 上 80%（0% ~ 80%）
        → 在右半 x 上 80% 區域取中央 3:4 portrait（width:height = 3:4）
        → 輸出 JPEG quality 85

    Args:
        cover_path: 本機 FS 路徑（非 URI）
        crop_spec: 裁切規格版本，目前只支援 "v1"
        focal: (x, y) 正規化臉心；None＝固定裁法；預設由端點偵測（外部未啟用時為 None）

    Returns:
        JPEG bytes，失敗回 None（不 raise）
    """
    # 取 mtime 作為 cache key 一部分（防 enrich 重生後拿到 stale bytes）
    try:
        mtime = os.stat(cover_path).st_mtime
    except OSError:
        # 檔案不存在或無法 stat → mtime=None → 跳過 cache，直接走主流程（會 fail 然後回 None）
        mtime = None

    if focal is _AUTO:
        focal = _auto_focal(cover_path) if mtime is not None else None
    focal_key = None if focal is None else (round(focal[0], 4), round(focal[1], 4))

    if mtime is not None:
        cache_key: Optional[tuple] = (cover_path, mtime, crop_spec, focal_key)
        cached = _cache_get(cache_key)
        if cached is not None:
            return cached
    else:
        cache_key = None

    try:
        from PIL import Image, ImageOps
    except ImportError:
        logger.warning("[actress_photo] PIL/Pillow 未安裝，無法 crop 影片封面")
        return None

    try:
        img = Image.open(cover_path)
        if focal is not None:
            # 端點臉心是轉正後座標（image_prep 送圖前 exif_transpose）；只在有焦點時對齊座標系
            img = ImageOps.exif_transpose(img)
        img_w, img_h = img.size

        if crop_spec == "v1":
            # 右半 50%~100% x，上 0%~80% y
            region_x0 = int(img_w * 0.5)
            region_y0 = 0
            region_x1 = img_w
            region_y1 = int(img_h * 0.8)

            region_w = region_x1 - region_x0
            region_h = region_y1 - region_y0

            # 在此 region 內取最大 3:4 portrait，置中
            # 3:4 → target_w / target_h = 3 / 4
            # 以 region 為限：
            #   target_w = min(region_w, region_h * 3 / 4)
            #   target_h = target_w * 4 / 3
            target_w = min(region_w, int(region_h * 3 / 4))
            target_h = int(target_w * 4 / 3)

            if focal is None:
                # 置中計算 offset
                cx = region_x0 + (region_w - target_w) // 2
                cy = region_y0 + (region_h - target_h) // 2
            else:
                x0 = min(max(int(focal[0] * img_w - target_w / 2), 0), img_w - target_w)
                y0 = min(max(int(focal[1] * img_h - target_h / 2), 0), img_h - target_h)
                cx, cy = x0, y0

            crop_box = (cx, cy, cx + target_w, cy + target_h)
            cropped = img.crop(crop_box)
        else:
            # 未知 spec：回 None
            logger.warning("[actress_photo] 未知 crop_spec: %s", crop_spec)
            return None

        buf = io.BytesIO()
        cropped.convert("RGB").save(buf, format="JPEG", quality=85)
        result = buf.getvalue()
        if cache_key is not None:
            _cache_put(cache_key, result)
        return result

    except Exception as e:
        logger.warning("[actress_photo] crop_video_cover 失敗 (%s): %s", cover_path, e)
        return None
