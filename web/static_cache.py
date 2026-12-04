"""
靜態檔快取策略：舊 /static/ 維持 no-cache；正式模式另掛版本＋指紋前綴做長快取。

目的：根治 heuristic caching。Starlette 原生 StaticFiles 只送 ETag + Last-Modified；
瀏覽器對「有 Last-Modified 但無 Cache-Control」套用 heuristic freshness（約 (now − Last-Modified) × 10%），
在 freshness 窗口內不重驗 → 重新部署後同檔名仍吃舊 JS/CSS，直到窗口過期或使用者 hard-reload。

`no-cache` 不是「不快取」；意為「可存快取，但每次必須帶 If-None-Match / If-Modified-Since 重驗」。
Starlette 已產 ETag + Last-Modified → 未變回 304（空 body），有變才回 200 新版，免 hard-reload。

正式模式另掛 `/static/v<VERSION>-<指紋>`，回應 `max-age=31536000, immutable`，讓切頁不必重問；
指紋在 import 時算一次（相對路徑＋大小＋st_mtime_ns → sha256 前 8 字），部署後內容變且重啟才換前綴。
dev（sys.argv 含 --reload）掛 `-dev` 前綴、維持 no-cache、不算指紋。

R6：模板原始碼仍寫 `/static/`；`VersionedStaticLoader` 在 get_source 時改寫成目前前綴。
讀模板的人看到的是未加版本的路徑，實際送出的 HTML 已帶前綴。

機制說明（post-construction mutation）：
  super().file_response(...) 回傳 200 FileResponse 或 304 NotModifiedResponse。
  對 200 路徑：直接是 FileResponse 物件，headers dict 可寫。
  對 304 路徑：是 NotModifiedResponse 物件，其 __init__ 在「建構時」已完成白名單過濾，
  建構後的 headers dict 仍可直接寫入（Python MutableHeaders 不設防）。
  我們在 super().file_response() 回傳後才 mutate，__init__ 早已執行完畢，
  白名單不再介入——header 直接寫入即生效。
  因此 200（FileResponse）與 304（NotModifiedResponse）兩條路均會帶 Cache-Control。
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
from pathlib import Path

from fastapi.staticfiles import StaticFiles
from jinja2 import FileSystemLoader

from core.version import VERSION

# issue #66：app 自己宣告 MIME，不交給 OS registry。
# 精簡版 Windows registry 會把 HKEY_CLASSES_ROOT\.js 的 Content Type 污染成
# text/plain，導致 ES module 被瀏覽器 strict-MIME 拒收。對 /static 下這幾個副檔名
# 一律以 WHATWG canonical MIME 回應，免疫於 OS registry / guess_type 的查表結果。
_FORCED_CONTENT_TYPES = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
}

_STATIC_ROOT = Path(__file__).resolve().parent / "static"


def static_fingerprint(root) -> str:
    """走訪 root 整棵樹（目錄與檔名排序），每檔相對路徑＋大小＋st_mtime_ns 餵 sha256，取前 8 字。"""
    digest = hashlib.sha256()
    base = Path(root)
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            path = Path(dirpath) / name
            rel = path.relative_to(base).as_posix()
            try:
                st = path.stat()
            except OSError:
                continue
            digest.update(f"{rel}:{st.st_size}:{st.st_mtime_ns}".encode())
    return digest.hexdigest()[:8]


def static_mode(argv, version, fingerprint_fn):
    """回傳 (prefix, cache_control)。argv 含 --reload 時為 -dev／no-cache，且不呼叫 fingerprint_fn。

    dev 判斷只看 argv 的 --reload；以 UVICORN_RELOAD 環境變數或程式內
    uvicorn.run(reload=True) 開自動重載不會被認出，會走正式長快取——開發請用
    --reload 旗標（run.sh 即是）。
    """
    if "--reload" in argv:
        return f"/static/v{version}-dev", "no-cache"
    return (
        f"/static/v{version}-{fingerprint_fn()}",
        "max-age=31536000, immutable",
    )


STATIC_PREFIX, STATIC_CACHE_CONTROL = static_mode(
    sys.argv,
    VERSION,
    lambda: static_fingerprint(_STATIC_ROOT),
)


class NoCacheStaticFiles(StaticFiles):
    """對 /static 的所有回應加 Cache-Control（預設 no-cache）。

    override file_response（同步方法，200 和 304 都經此）。
    在 super().file_response() 回傳後做 post-construction headers mutation，
    兩條回應路徑（200 FileResponse / 304 NotModifiedResponse）均有效。
    子類只覆寫 cache_control 類別屬性即可改 header 值（BE-API-02）。
    """

    cache_control = "no-cache"

    def file_response(self, full_path, *args, **kwargs):
        # super 回傳 200 FileResponse 或 304 NotModifiedResponse；
        # 兩者在 __init__ 執行後 headers dict 仍可直接寫入（post-construction mutation）。
        # 注意：NotModifiedResponse.__init__ 的白名單過濾在「建構時」已完成；
        # 我們在建構後才 mutate，故白名單不介入——header 直接寫入即生效。
        response = super().file_response(full_path, *args, **kwargs)
        response.headers["Cache-Control"] = self.cache_control
        # issue #66：依副檔名查表，命中才 post-construction 覆寫 Content-Type。
        # header 寫死後不再走 guess_type，對任何 mimetypes.init() / registry 重讀免疫。
        ext = os.path.splitext(str(full_path))[1].lower()
        forced = _FORCED_CONTENT_TYPES.get(ext)
        if forced is not None:
            response.headers["Content-Type"] = forced
        return response


class VersionedStaticFiles(NoCacheStaticFiles):
    """正式模式前綴 mount：長快取 immutable；沿用 file_response 注入與 MIME 表。"""

    cache_control = "max-age=31536000, immutable"


class VersionedStaticLoader(FileSystemLoader):
    """模板載入時把 "/static/ 改寫成目前 STATIC_PREFIX/（R6：原始碼仍是 /static/）。"""

    def get_source(self, environment, template):
        source, filename, uptodate = super().get_source(environment, template)
        source = re.sub(r'(?<=["\'(])/static/', f"{STATIC_PREFIX}/", source)
        return source, filename, uptodate
