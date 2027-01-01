"""入庫後 AI 後處理的接線（189a-T5）：哪條入庫路、什麼條件下會排。

決策與 lane 由 test_post_ingest_decide／test_post_ingest_lanes 守；本檔讓三條入庫路真的跑，
看翻譯有沒有寫回片名、焦點排了幾次、連不上時有沒有通知。翻譯服務是唯一多換的替身。
"""
import logging
import threading
import time
import xml.etree.ElementTree as ET

import pytest
from _app_sandbox import jpeg

from core import busy_gate, path_utils
from core.ai_services import post_ingest
from core.auto_organize import run_one_round
from core.config import load_config
from core.database import Video
from core.path_utils import to_file_uri
from core.scrapers.models import Video as ScrapedVideo
from core.translate_service import OllamaTranslateService

JP, ZH = "あおいの作品", "機器翻的片名"
UNCENSORED = "10musume"


def _wait(ready, seconds=10):
    deadline = time.monotonic() + seconds
    while not ready() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert ready()


def _idle():
    """翻譯工作在請求回來前就登記了；閒置＝排過的都做完。"""
    _wait(lambda: busy_gate.current() is None)


@pytest.fixture
def translations(app_sandbox, monkeypatch, caplog):
    """開著自動翻譯；回傳「翻過哪些字」。"""
    asked = []

    async def translate(_service, text, *_a, **_kw):
        asked.append(text)
        return ZH

    monkeypatch.setattr(OllamaTranslateService, "translate_or_raise", translate)
    app_sandbox.write_config(translate={"enabled": True})
    app_sandbox.images(lambda url: jpeg())
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title=JP, maker=UNCENSORED, cover_url="https://img.test/c.jpg"))
    caplog.set_level(logging.INFO, logger=post_ingest.logger.name)
    return asked


def _routes(caplog):
    return [m.split("route=")[1].split()[0] for m in caplog.messages if m.startswith("[post_ingest] route=")]


def _scrape(client, video, **meta):
    resp = client.post("/api/scrape-single", json={
        "file_path": str(video), "number": "ABC-001",
        "metadata": {"title": JP, "maker": UNCENSORED, "cover": "https://img.test/c.jpg", **meta},
    })
    assert resp.status_code == 200, resp.text
    return resp.json()


def _in_library(app_sandbox, folder="lib", **extra):
    """已經在片庫裡的一部片：有 NFO、封面、資料列，片名還是日文。"""
    video = app_sandbox.film(
        app_sandbox.folder(folder, **extra) / "ABC-001.mp4",
        nfo=f"<title>{JP}</title><num>ABC-001</num>", cover=jpeg())
    app_sandbox.repo().upsert(Video(
        path=to_file_uri(str(video)), number="ABC-001", title=JP, maker=UNCENSORED, nfo_mtime=1.0,
        cover_path=to_file_uri(str(video.with_suffix(".jpg")))))
    return video


def _enrich(client, video, **body):
    resp = client.post("/api/enrich-single", json={"file_path": str(video), "number": "ABC-001", **body})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _focal_jobs(app_sandbox):
    return [uri for kind, uri in app_sandbox.jobs if kind == "focal"]


def _title(app_sandbox, path):
    return app_sandbox.repo().get_by_path(to_file_uri(str(path))).title


@pytest.mark.parametrize("edited", [False, True], ids=["not_edited", "title_edited"])
def test_scrape_single_translates_unless_title_was_edited(client, app_sandbox, translations, caplog, edited):
    """整理進片庫 → 片名自動翻好、NFO 跟著改；手改過的片名不會被蓋掉。焦點只排一次。"""
    video = app_sandbox.film(app_sandbox.folder("lib") / "ABC-001.mp4")
    title = "あおいの手改片名" if edited else JP

    body = _scrape(client, video, title=title, **({"_titleEdited": True} if edited else {}))
    _idle()

    assert (body["success"], body["db_sync_status"]) == (True, "synced"), body
    expected = title if edited else ZH
    assert translations == ([] if edited else [title])
    assert _title(app_sandbox, body["new_filename"]) == expected
    assert ET.parse(body["nfo_path"]).getroot().findtext("title") == f"[ABC-001]{expected}"
    assert _focal_jobs(app_sandbox) == [to_file_uri(body["new_filename"])]
    assert _routes(caplog) == ["scrape_single"]


@pytest.mark.parametrize("case", ["plain", "preserve_title", "path_mapped"])
def test_rescrape_translates_the_row_it_wrote(client, app_sandbox, translations, caplog, monkeypatch, case):
    """重刮 → 新片名自動翻譯；勾「保留片名」不翻；設了路徑對映也找得到剛寫的那一列。"""
    video = _in_library(app_sandbox)
    if case == "path_mapped":
        monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")
        app_sandbox.write_config(gallery={"path_mappings": {str(video.parent): "//NAS/share"}})

    body = _enrich(client, video, mode="refresh_full", overwrite_existing=True,
                   preserve_title=case == "preserve_title")
    _idle()

    assert body["success"] is True, body
    assert translations == ([] if case == "preserve_title" else [JP])
    assert _title(app_sandbox, video) == (JP if case == "preserve_title" else ZH)
    assert len(_focal_jobs(app_sandbox)) == 1
    assert _routes(caplog) == ["enrich_rescrape"]


@pytest.mark.parametrize("preserve", [False, True], ids=["plain", "preserve_title"])
def test_readonly_rescrape_translates(client, app_sandbox, translations, caplog, tmp_path, preserve):
    """唯讀來源重刮也一樣。"""
    video = _in_library(app_sandbox, "ro", readonly=True, output_path=str(tmp_path / "out"))

    body = _enrich(client, video, readonly_action="rescrape", preserve_title=preserve)
    _idle()

    assert body["success"] is True, body
    assert translations == ([] if preserve else [JP])
    assert _title(app_sandbox, video) == (JP if preserve else ZH)
    assert _routes(caplog) == ["readonly_rescrape"]


@pytest.mark.parametrize("case", ["no_overwrite", "fill_missing", "enrich_failed", "readonly_ingest", "batch"])
def test_filling_in_does_not_run_ai(client, app_sandbox, translations, tmp_path, case):
    """只是補缺、重刮失敗、唯讀補完、批次補完 → 不自動翻譯。"""
    extra = {"readonly": True, "output_path": str(tmp_path / "out")} if case == "readonly_ingest" else {}
    video = _in_library(app_sandbox, **extra)
    if case == "no_overwrite":
        video.with_suffix(".jpg").unlink()   # 有東西可寫才不會被「什麼都不寫」的防呆擋下
        assert _enrich(client, video, mode="refresh_full", overwrite_existing=False)["success"] is True
    elif case == "fill_missing":
        assert _enrich(client, video, mode="fill_missing", overwrite_existing=True)["success"] is True
    elif case == "enrich_failed":
        app_sandbox.sources(javbus=lambda number: None)
        assert _enrich(client, video, mode="refresh_full", overwrite_existing=True)["success"] is False
    elif case == "readonly_ingest":
        assert _enrich(client, video, readonly_action="ingest")["success"] is True
    else:
        resp = client.post("/api/batch-enrich", json={
            "items": [{"file_path": str(video), "number": "ABC-001"}],
            "mode": "refresh_full", "overwrite_existing": True})
        assert '"success": 1' in resp.text, resp.text
    _idle()

    assert translations == []


@pytest.mark.parametrize("case", ["not_linked", "organize_failed"])
def test_scrape_single_outside_library_does_not_run_ai(client, app_sandbox, translations, tmp_path, case):
    """整理片庫以外的檔、或整理沒成功 → 就算目的路徑留著舊資料列，也不自動翻譯。"""
    video = app_sandbox.film(tmp_path / "downloads" / "ABC-001.mp4")
    app_sandbox.write_config(scraper={"create_folder": False, "filename_format": "{num}"})
    app_sandbox.repo().upsert(Video(path=to_file_uri(str(video)), number="ABC-001", title=JP, nfo_mtime=1.0))
    if case == "organize_failed":
        video.unlink()

    body = _scrape(client, video)
    _idle()

    assert body["success"] is (case == "not_linked"), body
    assert translations == []


def _notices(client):
    return [n["title_key"] for n in client.get("/api/notifications").json()["items"]]


def _tags_server_down(app_sandbox):
    app_sandbox.write_config(translate={"ollama": {"url": "http://127.0.0.1:1", "model": "m"}},
                             ai_services={"tags": {"enabled": True, "provider": "ollama", "model": "m"}})


def test_scrape_single_ai_unreachable_stays_quiet(client, app_sandbox, translations, caplog):
    """手動整理時 AI 連不上 → 只寫日誌，側欄不跳通知。"""
    _tags_server_down(app_sandbox)
    post_ingest.begin_round()
    client.delete("/api/notifications")

    _scrape(client, app_sandbox.film(app_sandbox.folder("lib") / "ABC-001.mp4"))
    _wait(lambda: "tags failed reason=unreachable" in caplog.text)
    _idle()

    assert "notif.ai_tags_unreachable" not in _notices(client)


def _auto_round(app_sandbox, number, registered=True):
    lib = app_sandbox.media / "fav"
    if not lib.exists():
        if registered:
            app_sandbox.folder("fav")
        app_sandbox.write_config(search={"favorite_folder": str(lib)})
    video = app_sandbox.film(lib / f"{number}.mp4", size=1024)
    run_one_round(load_config())
    return video


def test_auto_organize_translates_detects_faces_and_notifies_each_round(client, app_sandbox, translations, caplog):
    """定時整理進片庫的片：片名翻好、焦點排一次；AI 連不上時每一輪各通知一次。"""
    _tags_server_down(app_sandbox)
    client.delete("/api/notifications")

    for count, number in enumerate(["AAA-001", "BBB-002"], 1):
        _auto_round(app_sandbox, number)
        _wait(lambda: _notices(client).count("notif.ai_tags_unreachable") == count)
        _idle()

    assert translations == [JP, JP]
    assert sorted(v.title for v in app_sandbox.repo().get_all()) == [ZH, ZH]
    assert len(_focal_jobs(app_sandbox)) == 2
    assert _routes(caplog) == ["auto_organize", "auto_organize"]


def test_auto_organize_outside_library_does_not_run_ai(app_sandbox, translations):
    """定時整理的資料夾不在片庫清單 → 只有整理本身的翻譯，入庫後的 AI 不跑（舊資料列不會被拿來用）。"""
    app_sandbox.write_config(scraper={"create_folder": False, "filename_format": "{num}"})
    video = app_sandbox.media / "fav" / "AAA-001.mp4"
    app_sandbox.repo().upsert(Video(
        path=to_file_uri(str(video)), number="AAA-001", title=JP, maker=UNCENSORED, nfo_mtime=1.0,
        cover_path=to_file_uri(str(video.with_suffix(".jpg")))))

    _auto_round(app_sandbox, "AAA-001", registered=False)
    _idle()

    assert video.with_suffix(".jpg").exists()
    assert translations == [JP]
    assert _focal_jobs(app_sandbox) == []


def test_scrape_single_returns_200_while_translation_blocked(client, app_sandbox, translations, monkeypatch):
    started, release, done, box = threading.Event(), threading.Event(), threading.Event(), {}

    async def slow_translate(*_a, **_kw):
        started.set()
        release.wait(10)
        return ZH

    monkeypatch.setattr(OllamaTranslateService, "translate_or_raise", slow_translate)
    video = app_sandbox.film(app_sandbox.folder("lib") / "ABC-001.mp4")

    def post():
        box["body"] = _scrape(client, video)
        done.set()

    thread = threading.Thread(target=post, daemon=True)
    try:
        thread.start()
        if not done.wait(5):
            pytest.fail("scrape-single 回應被翻譯 job 擋住")
        assert box["body"]["success"] is True
        assert started.wait(5)
    finally:
        release.set()
    thread.join(5)
    _idle()
