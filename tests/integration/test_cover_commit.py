"""235c：整理換了封面，牆上與大圖當下就是新的；同一張圖的手動裁切留著。"""
import asyncio
import sqlite3

import httpx
import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video, VideoRepository
from core.path_utils import to_file_uri
from core.scrapers import models
from web.app import app


@pytest.fixture
def home(client, app_sandbox):
    lib = app_sandbox.folder("lib")
    app_sandbox.sources(javbus=lambda n: models.Video(number=n, title="新", source="javbus", cover_url="https://t/c.jpg"))
    app_sandbox.client, app_sandbox.lib = client, lib
    app_sandbox.config = lambda **scraper: app_sandbox.write_config(
        search={"favorite_folder": str(lib)}, gallery={"min_size_mb": 0}, scraper=scraper, thumbnail_cache_enabled=True)

    def old_film(cropped=True):
        """已在片庫、沒按過更新片庫（沒簽章）、紅封面、手動裁切過。"""
        video = app_sandbox.film(lib / "SONE-205.mp4", cover=jpeg("red"))
        uri, cover = to_file_uri(str(video)), to_file_uri(str(video.with_suffix(".jpg")))
        app_sandbox.repo().upsert(Video(path=uri, number="SONE-205", cover_path=cover))
        assert not cropped or app_sandbox.repo().update_manual_focal(uri, "0.2000,0.5000", cover)
        return video

    app_sandbox.old_film = old_film
    return app_sandbox


def organize(home, video, number="SONE-205"):
    meta = {"number": number, "title": "新", "maker": "S1", "cover": "https://t/c.jpg"}
    body = {"file_path": str(video), "number": number, "metadata": meta}
    assert home.client.post("/api/scrape-single", json=body).json()["success"]


def auto_organize(home):
    async def go():
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            await c.post("/api/search/auto-organize/run-now")
            while (await c.get("/api/search/auto-organize/status")).json()["running"]:
                await asyncio.sleep(0.02)
    asyncio.run(go())


def screen(home):
    """(牆上顏色, 大圖顏色, 大圖網址, 片庫列)。"""
    [video] = home.lib.rglob("*.mp4")
    uri = to_file_uri(str(video))
    wall = home.client.get("/api/gallery/thumb", params={"path": uri})
    [card] = home.client.get("/api/showcase/videos").json()["videos"]
    big = home.client.get(card["cover_full_url"])
    return color_of(wall.content), color_of(big.content), card["cover_full_url"], home.repo().get_by_path(uri)


@pytest.mark.parametrize("case, color", [("manual", "blue"), ("auto", "blue"), ("other_file", "green")])
def test_new_cover_resets_manual_crop(home, case, color):
    home.config(create_folder=False)
    video = home.old_film()
    url = screen(home)[2]
    if case == "other_file":  # 抓不到圖、改名後掃描改挑 folder.jpg
        (video.parent / "folder.jpg").write_bytes(jpeg(color))
    home.images(lambda _url: 404 if case == "other_file" else jpeg(color))
    auto_organize(home) if case == "auto" else organize(home, video)
    wall, big, new_url, row = screen(home)
    assert (wall, big, row.crop_mode, new_url != url) == (color, color, "auto", True)


def test_same_image_keeps_manual_crop(home):
    home.config(create_folder=True)
    video = home.old_film()
    url = screen(home)[2]
    home.images(lambda _url: jpeg("red"))
    organize(home, video)
    wall, big, new_url, row = screen(home)
    assert (wall, big, row.crop_mode, row.auto_focal, new_url != url) == ("red", "red", "manual", "0.2000,0.5000", True)


def test_unreadable_old_cover_follows_wrote(home):
    home.config(create_folder=False)
    video = home.old_film()
    video.with_suffix(".jpg").unlink()
    home.images(lambda _url: jpeg("blue"))
    organize(home, video)
    assert screen(home)[3].crop_mode == "auto"


def test_autofocus_queued_once(home):
    home.config()
    video = home.film(home.lib / "FC2-PPV-1234567.mp4")
    home.images(lambda _url: jpeg("red"))
    organize(home, video, "FC2-PPV-1234567")
    assert [job[0] for job in home.jobs].count("focal") == 1


@pytest.mark.parametrize("broken", ["reset_focal_to_auto", "get_by_path"])
def test_cleanup_failure_still_succeeds(home, monkeypatch, broken):
    """收尾讀庫／寫庫失敗：整理照樣成功、牆上是新圖、不記簽章（更新片庫才補得回來）。"""
    home.config(create_folder=False, filename_format="{num}")  # 檔名不變，牆上走同一張舊縮圖
    video = home.old_film(cropped=False)
    assert screen(home)[0] == "red"
    home.images(lambda _url: jpeg("blue"))
    real, real_repath = getattr(VideoRepository, broken), VideoRepository.repath
    armed, fired = [], []

    def fail(*args):
        if armed and not fired:
            fired.append(True)
            raise sqlite3.OperationalError("database is locked")
        return real(*args)

    # 只打入庫之後的那一次
    monkeypatch.setattr(VideoRepository, "repath", lambda *args: armed.append(real_repath(*args)))
    monkeypatch.setattr(VideoRepository, broken, fail)
    organize(home, video)
    wall, _, _, row = screen(home)
    assert (fired, wall, home.repo().get_cover_sig(row.path)) == ([True], "blue", None)
