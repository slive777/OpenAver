"""POST /api/scrape-single 整理完進片庫這一段：寫不進、路徑對映、唯讀來源、排焦點。

一律讓產品真的整理檔案，看回應、片庫列與排了什麼背景工作。
"""
import pytest
from _app_sandbox import jpeg

from core import path_utils
from core.database import VideoRepository
from core.path_utils import to_file_uri
from core.scrapers.models import Video as ScrapedVideo


def _organize(client, video, **meta):
    resp = client.post("/api/scrape-single", json={
        "file_path": str(video), "number": "ABC-001",
        "metadata": {"title": "Test Title", "cover": "https://img.test/c.jpg", **meta},
    })
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.fixture
def lib(app_sandbox):
    app_sandbox.images(lambda url: jpeg())
    return app_sandbox.folder("lib")


def test_scrape_single_db_sync_status_failed_on_upsert_exception(client, app_sandbox, lib, monkeypatch):
    """片庫寫入失敗 → 整理仍算成功（檔案已經搬好），回報 failed。"""
    def boom(*_a, **_kw):
        raise Exception("DB write error")

    monkeypatch.setattr(VideoRepository, "repath", boom)
    video = app_sandbox.film(lib / "ABC-001.mp4")

    body = _organize(client, video)

    assert (body["success"], body["db_sync_status"]) == (True, "failed"), body


def test_organized_row_follows_path_mappings_and_title_format(client, app_sandbox, lib, monkeypatch):
    """設了路徑對映與自訂 NFO 片名格式 → 片庫那一列用對映後的路徑；沿用舊 NFO（另一個格式的同一部）時片名不帶格式前綴。"""
    monkeypatch.setattr(path_utils, "CURRENT_ENV", "wsl")
    mappings = {str(lib): "//NAS/share"}
    app_sandbox.write_config(
        gallery={"path_mappings": mappings},
        scraper={"nfo_title_format": "{title} ({num})", "folder_layers": ["{num}"], "filename_format": "{num}"})
    app_sandbox.film(lib / "ABC-001" / "ABC-001.mp4", nfo="<title>手改片名 (ABC-001)</title><num>ABC-001</num>")
    video = app_sandbox.film(lib / "ABC-001.mkv")

    body = _organize(client, video)

    assert body["db_sync_status"] == "synced", body
    uri = to_file_uri(body["new_filename"], mappings)
    assert uri != to_file_uri(body["new_filename"])
    assert [(v.path, v.title) for v in app_sandbox.repo().get_all()] == [(uri, "手改片名")]


@pytest.mark.parametrize("where", ["number_not_given", "unc", "file_uri"])
def test_scrape_single_readonly_blocks_organize(client, app_sandbox, where):
    """唯讀來源的片按「整理」（沒帶資料）→ 只回唯讀提示：不問任何來源、不動任何檔。"""
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(number=number, title="t"))
    if where == "unc":
        app_sandbox.write_config(gallery={"directories": [{"path": r"\\server\share", "readonly": True}]})
        path, video = r"\\server\share\ABC-001.mp4", None
    else:
        video = app_sandbox.film(app_sandbox.folder("ro", readonly=True) / "ABC-001.mp4")
        path = to_file_uri(str(video)) if where == "file_uri" else str(video)
    body = {"file_path": path} if where == "number_not_given" else {"file_path": path, "number": "ABC-001"}

    data = client.post("/api/scrape-single", json=body).json()

    assert data["success"] is False and "唯讀" in data["error"], data
    assert app_sandbox.asked == []
    if video:
        assert [p.name for p in video.parent.rglob("*")] == [video.name]


@pytest.mark.parametrize("readable", [True, False])
def test_focal_readback_error_still_returns_success(client, app_sandbox, lib, monkeypatch, readable):
    """無碼片整理完要排焦點；排之前讀片庫出錯 → 整理照樣回成功，只是沒排。"""
    if not readable:
        def boom(*_a, **_kw):
            raise RuntimeError("DB locked")

        monkeypatch.setattr(VideoRepository, "get_by_path", boom)
    video = app_sandbox.film(lib / "ABC-001.mp4")

    body = _organize(client, video, maker="10musume")

    assert (body["success"], body["db_sync_status"]) == (True, "synced"), body
    focal = [uri for kind, uri in app_sandbox.jobs if kind == "focal"]
    assert focal == ([to_file_uri(body["new_filename"])] if readable else [])
