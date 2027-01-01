"""寫完一部片之後的收尾（core/after_write.py）：八條路各該發生什麼；任一件壞掉，照樣說成功、其他件照做。

看的是做完之後的樣子（片名翻好了、書籤移掉了、查不到的記憶清了、排了什麼背景工作），期望值逐條手寫。
"""
import json
import time

import pytest
from _app_sandbox import jpeg

from core.auto_organize import run_one_round
from core.config import load_config
from core.database import Video, WishlistRepository, organize_failures
from core.path_utils import to_file_uri
from core.scrapers.models import Video as ScrapedVideo

NUM, JP, ZH = "ABC-001", "あおいの作品", "機器翻的片名"

# 每條路做完之後看得到的：翻譯＝片名翻好、對焦／影片資訊＝排了背景工作、記憶＝「查不到」清掉、書籤＝移掉
DONE = {
    "organize": {"翻譯", "對焦", "影片資訊", "記憶"},
    "auto_organize": {"翻譯", "對焦", "影片資訊", "記憶", "書籤"},   # 書籤是整輪最後對一次
    "rescrape": {"翻譯", "對焦", "書籤"},
    "fill": {"翻譯", "對焦", "書籤"},                                # 第一次拿到資料才翻譯
    "readonly_rescrape": {"翻譯", "對焦", "書籤"},
    "readonly_fill": {"翻譯", "對焦", "書籤"},
    "batch": {"翻譯", "對焦"},                                       # 批次故意不逐部移書籤（通知會灌爆）
    "readonly_batch": {"翻譯", "對焦"},
}
# 弄壞哪裡 → 那條路因此少掉哪幾件（沒列的路用不到它）
FAULTS = {
    "core.thumbnail_cache.invalidate": dict.fromkeys(DONE, set()),
    "core.ai_services.post_ingest.run_after_ingest": {
        "organize": {"翻譯"}, "auto_organize": {"對焦"}, "rescrape": {"翻譯"}, "readonly_rescrape": {"翻譯"}},   # 定時的片名在整理前就翻好
    "core.database.organize_failures.clear_on_success": {"organize": {"記憶"}, "auto_organize": {"記憶"}},
    "core.media_probe_worker.MediaProbeWorker.submit": {"organize": {"影片資訊"}, "auto_organize": {"影片資訊"}},
    "core.database.VideoRepository.set_cover_signature": dict.fromkeys(DONE, set()),
    "web.routers.scraper.reconcile_wishlist": {
        "rescrape": {"書籤"}, "fill": {"書籤"}, "readonly_rescrape": {"書籤"}, "readonly_fill": {"書籤"}},
}


def run(client, app, route):
    """跑一次那條路；照它自己的回報方式確認「說成功」。"""
    if route == "auto_organize":
        folder = app.folder("lib")
        app.write_config(search={"favorite_folder": str(folder)}, gallery={"min_size_mb": 0})
        app.film(folder / f"{NUM}.mp4", size=1024)
        result = run_one_round(load_config())
        assert (result["added"], result["failed"]) == ([NUM], []), result
        return
    readonly = route.startswith("readonly")
    out = {"output_path": str(app.media / "out")} if readonly else {}
    video = app.film(app.folder("lib", readonly=readonly, **out) / f"{NUM}.mp4")
    if route == "organize":
        data = client.post("/api/scrape-single", json={"file_path": str(video), "number": NUM, "metadata": {
            "title": JP, "maker": "10musume", "cover": "https://img.test/c.jpg"}}).json()
        assert (data["success"], data["db_sync_status"]) == (True, "synced"), data
        return
    item = {"file_path": to_file_uri(str(video)), "number": NUM}
    app.repo().upsert(Video(path=item["file_path"], number=NUM))   # 掃進片庫了，還沒有資料
    if route.endswith("batch"):
        text = client.post("/api/batch-enrich", json={"items": [item], "mode": "refresh_full", "overwrite_existing": True}).text
        done = [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")][-1]
        assert done["summary"] == {"total": 1, "success": 1, "failed": 0}, text   # 不可以成功又算一次失敗
        return
    again = route.endswith("rescrape")
    data = client.post("/api/enrich-single", json={
        **item, "mode": "refresh_full" if again else "fill_missing", "overwrite_existing": again,
        "readonly_action": "rescrape" if again else "ingest"}).json()
    assert data["success"] is True, data


@pytest.mark.parametrize("route, broken", [(route, None) for route in DONE] + [
    (route, fault) for fault, routes in FAULTS.items() for route in routes])
def test_what_is_done_after_a_film_is_written(client, app_sandbox, monkeypatch, route, broken):
    app_sandbox.translates(lambda text: ZH)
    app_sandbox.images(lambda url: jpeg())
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title=JP, maker="10musume", cover_url="https://img.test/c.jpg"))
    WishlistRepository().add(NUM, title="想要的片")
    long_ago = time.time() - 2 * 86400   # 過了一天的失敗記憶：定時整理不會跳過，但還在
    organize_failures.record_failure("not_found", NUM, NUM, now=long_ago)
    hit = []
    if broken:
        def boom(*_args, **_kw):
            hit.append(True)
            raise OSError("這件收尾壞了")
        monkeypatch.setattr(broken, boom)

    run(client, app_sandbox, route)
    app_sandbox.finish_background()

    jobs = {kind for kind, _uri in app_sandbox.jobs}
    seen = {"翻譯": [v.title for v in app_sandbox.repo().get_all()] == [ZH], "對焦": "focal" in jobs,
            "影片資訊": "probe" in jobs, "書籤": WishlistRepository().list_all() == [],
            "記憶": not organize_failures.should_skip("not_found", NUM, now=long_ago + 1)}
    assert {what for what, ok in seen.items() if ok} == DONE[route] - (FAULTS[broken][route] if broken else set())
    assert hit or not broken, "故障沒有被叫到"
