"""一份剛裝好、乾淨的 App（`app_sandbox` fixture 的本體；為什麼這樣搭見 test-rules.md R7）。

測試只說「設定長怎樣、資料夾裡有什麼、哪個來源查得到、圖抓不抓得到」。資料根靠環境變數、設定走產品自己的讀寫，
外網只換兩個點（`BaseScraper.search`、`HTTPAdapter.send`），翻譯換在各翻譯服務類別上，所以不必知道哪個模組會去讀，函式搬家也不用改測試。
陷阱：測試檔還掛著 `isolate_reconcile_db` 會把 `get_db_path` 換到另一個空庫、蓋掉這裡的，背景工作看起來「沒事可做」而不報錯。
"""
import io
import time
from pathlib import Path

import requests
from PIL import Image

import core.scrapers  # noqa: F401  載入全部內建來源，`BaseScraper.__subclasses__()` 才齊
from core import config as core_config
from core.actor_avatar_queue import ActorAvatarQueue
from core.ai_services import post_ingest
from core.data_root import get_project_root
from core.database import VideoRepository, init_db
from core.focal.worker import FocalWorker
from core.media_probe_worker import MediaProbeWorker
from core.scrapers.base import BaseScraper
from core.translate_service import TranslateError, TranslateService


def jpeg(color="red", size=(800, 538)) -> bytes:
    """一張純色的封面。"""
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def color_of(image) -> str:
    """這張圖（路徑或 bytes）是 red／green／blue 哪一張，用來認出它是誰的。"""
    with Image.open(io.BytesIO(image) if isinstance(image, bytes) else image) as im:
        pixel = im.convert("RGB").getpixel((im.width // 2, im.height // 2))
    return ("red", "green", "blue")[pixel.index(max(pixel))]


class AppSandbox:
    def __init__(self, root: Path, media: Path, monkeypatch):
        self.root, self.media, self._mp = root, media, monkeypatch  # 資料根、放影片的地方
        self.db_path = root / "openaver.db"
        self.asked: list = []   # 問過哪些來源：(來源, 番號)
        self.fetched: list = []     # 真的送出去的圖片請求：(網址, 請求標頭, 代理)
        self.translated: list = []  # 送去翻譯的原文
        self.jobs: list = []    # 背景工作預設只記不做：("focal"|"probe", 影片 URI)、("avatar", 女優)
        self.run_jobs = False   # True＝真的在背景做（要等結果的測試才開）
        monkeypatch.setattr(core_config, "CONFIG_PATH", root / "config.json")
        monkeypatch.setattr(core_config, "CONFIG_DEFAULT_PATH", get_project_root() / "web" / "config.default.json")
        monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", root / "Gfriends")
        self._hold(FocalWorker, lambda _kind, uri, *_a: [("focal", uri)])
        self._hold(MediaProbeWorker, lambda uri, *_a: [("probe", uri)])
        self._hold(ActorAvatarQueue, lambda jobs: [("avatar", job.name) for job in jobs])
        init_db(self.db_path)

    def _hold(self, worker, describe):
        submit = worker.submit

        def held(queue, *args, **kwargs):
            if self.run_jobs:
                return submit(queue, *args, **kwargs)
            self.jobs.extend(describe(*args))
        self._mp.setattr(worker, "submit", held)

    def repo(self) -> VideoRepository:
        return VideoRepository(self.db_path)

    # ── 設定：一開始是新安裝的預設值 ──
    def write_config(self, **sections) -> None:
        """改幾欄設定，其餘照舊。例：`write_config(scraper={"external_manager": "jellyfin"})`。"""
        def change(config):
            for name, value in sections.items():
                config[name] = {**config[name], **value} if isinstance(value, dict) else value
        core_config.mutate_config(change)

    def folder(self, name="lib", **extra) -> Path:
        """設定頁多加一個片庫資料夾（`readonly=True` 就是唯讀來源）。"""
        path = self.media / name
        path.mkdir(parents=True)
        core_config.mutate_config(
            lambda config: config["gallery"]["directories"].append({"path": str(path), **extra}))
        return path

    # ── 磁碟 ──
    @staticmethod
    def film(path: Path, nfo=None, cover=None, size=10) -> Path:
        """放一個影片檔；`nfo`＝<movie> 裡面的內容，`cover`＝封面圖的 bytes。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"v" * size)
        if nfo is not None:
            path.with_suffix(".nfo").write_text(f"<movie>{nfo}</movie>", encoding="utf-8")
        if cover is not None:
            path.with_suffix(".jpg").write_bytes(cover)
        return path

    def enable_sources(self, *ids) -> None:
        """設定頁的來源：只開 `ids`，照這個順序。"""
        def change(config):
            for row in config["sources"]:
                row["enabled"] = row["id"] in ids
                row["order"] = ids.index(row["id"]) if row["enabled"] else 100 + row["order"]
        core_config.mutate_config(change)

    # ── 外網（只有這兩個點）──
    def sources(self, **answers) -> None:
        """只開列出的來源；值＝`番號 -> Video | None`，給 None 就是查無。沒列的內建來源也一律查無，不連外。"""
        def search(scraper, number):
            self.asked.append((scraper.source_name, number))
            answer = answers.get(scraper.source_name)
            return answer(number) if answer else None
        for cls in BaseScraper.__subclasses__():
            self._mp.setattr(cls, "search", search)
        self.enable_sources(*answers)

    def images(self, answer) -> None:
        """圖床：`answer(網址)` 回圖的 bytes、HTTP 狀態碼或 (狀態碼, 標頭, bytes)（轉址、content-type）；回 None ＝連不上。"""
        def send(_adapter, request, proxies=None, **_kwargs):
            self.fetched.append((request.url, request.headers, dict(proxies or {})))
            got = answer(request.url)
            if got is None:
                raise requests.exceptions.ConnectionError(request.url)
            if not isinstance(got, tuple):
                got = (got, {}, b"") if isinstance(got, int) else (200, {}, got)
            response = requests.Response()
            response.url, response.request = request.url, request
            response.status_code, headers, response._content = got
            response._content_consumed = True
            response.headers.update(headers)
            return response
        self._mp.setattr(requests.adapters.HTTPAdapter, "send", send)

    # ── 翻譯與背景 AI ──
    def translates(self, answer) -> None:
        """開啟翻譯：`answer(原文)` 回譯文。answer 給 None、回 None 或丟例外＝連不上；要別種失敗就丟 `TranslateError`。"""
        async def translate(_service, text, *_args, **_kwargs):
            self.translated.append(text)
            try:
                got = answer(text) if answer else None
            except TranslateError:
                raise
            except Exception:
                got = None
            if got is None:
                raise TranslateError("connection_failed", None, "", "offline")
            return got
        for cls in TranslateService.__subclasses__():
            self._mp.setattr(cls, "translate_or_raise", translate)
            self._mp.setattr(cls, "translate_plot_or_raise", translate)
        self.write_config(translate={"enabled": True})

    @staticmethod
    def finish_background(seconds=10) -> None:
        """等入庫後排進背景的翻譯／標籤／相似做完。產品沒有公開的 join，只能看它的佇列。"""
        deadline = time.monotonic() + seconds
        while any(lane.queue.unfinished_tasks for lane in list(post_ingest._LANES.values())):
            assert time.monotonic() < deadline, "背景工作逾時"
            time.sleep(0.02)
