"""235c：整理換了封面，牆上與大圖當下就是新的；同一張圖的手動裁切留著。"""
import asyncio
import sqlite3
from pathlib import Path

import httpx
import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video, VideoRepository
from core.organizer import organize_file
from core.path_utils import to_file_uri, uri_to_fs_path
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
    [card] = home.client.get("/api/showcase/videos?for=web").json()["videos"]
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


@pytest.mark.parametrize("auto", [False, True])
def test_same_image_keeps_manual_crop(home, auto):
    home.config(create_folder=True)
    video = home.old_film()
    url = screen(home)[2]
    home.images(lambda _url: jpeg("red"))
    auto_organize(home) if auto else organize(home, video)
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


def rescrape(home, video):
    body = {"file_path": to_file_uri(str(video)), "number": "SONE-205", "mode": "refresh_full", "overwrite_existing": True}
    return home.client.post("/api/enrich-single", json=body).json()


def card(home, video):
    """(縮圖顏色, 大圖網址, 片庫列)。"""
    uri = to_file_uri(str(video))
    wall = home.client.get("/api/gallery/thumb", params={"path": uri})
    rows = home.client.get("/api/showcase/videos?for=web").json()["videos"]
    url = next(
        (
            r["cover_full_url"]
            for c in rows
            for r in [c, *(c.get("versions") or [])]
            if r["path"] == uri
        ),
        None,
    )
    return color_of(wall.content), url, home.repo().get_by_path(uri)


def readonly_film(home, tmp_path):
    """唯讀來源的一片：產出已在輸出夾、紅封面、手動裁切過。回 (影片, 輸出的封面檔)。"""
    nas = home.folder("nas", readonly=True, output_path=str(tmp_path / "out"))
    home.config()
    home.images(lambda _url: jpeg("red"))
    video = home.film(nas / "SONE-205.mp4")
    home.client.get("/api/gallery/generate")
    cover = home.repo().get_by_path(to_file_uri(str(video))).cover_path
    body = {"path": to_file_uri(str(video)), "focal": "0.2000,0.5000", "expected_cover_path": cover}
    assert home.client.post("/api/showcase/video/save-focal", json=body).json()["success"]
    assert card(home, video)[2].crop_mode == "manual"
    return video, Path(uri_to_fs_path(cover))


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


@pytest.mark.parametrize("readonly, color", [(False, "red"), (False, "blue"), (True, "red"), (True, "blue")])
def test_rescrape_keeps_crop_only_for_same_image(home, tmp_path, readonly, color):
    home.config()
    video = readonly_film(home, tmp_path)[0] if readonly else home.old_film()
    url, source = card(home, video)[1], files(video.parent)
    home.images(lambda _url: jpeg(color))
    assert rescrape(home, video)["success"]
    wall, new_url, row = card(home, video)
    assert (wall, row.crop_mode, new_url != url) == (color, "manual" if color == "red" else "auto", True)
    assert not readonly or files(video.parent) == source  # 唯讀來源一個位元組都不寫


def test_cover_saved_nfo_failed_still_refreshes(home):
    home.config()
    video = home.old_film()
    assert card(home, video)[0] == "red"
    video.with_suffix(".nfo").mkdir()
    home.images(lambda _url: jpeg("blue"))
    result = rescrape(home, video)
    wall, _, row = card(home, video)
    assert (result["success"], result["cover_written"], wall, row.crop_mode) == (False, True, "blue", "auto")


def test_readonly_reused_output_image_keeps_crop(home, tmp_path):
    video, cover = readonly_film(home, tmp_path)
    cover.rename(cover.with_suffix(".png"))  # 輸出夾只剩 .png：補完沿用它、不寫圖
    body = {"file_path": to_file_uri(str(video)), "number": "SONE-205", "mode": "fill_missing"}
    assert home.client.post("/api/enrich-single", json=body).json()["success"]
    row = card(home, video)[2]
    assert (row.cover_path.endswith(".png"), row.crop_mode, row.auto_focal) == (True, "manual", "0.2000,0.5000")


@pytest.mark.parametrize("target", ["SONE-205.mp4", "SONE-205.mkv"])
def test_shared_cover_other_card_follows(home, target):
    home.config()
    videos = [home.old_film(), home.film(home.lib / "SONE-205.mkv", size=11)]
    home.client.get("/api/gallery/generate")
    hit, other = videos if target.endswith("mp4") else videos[::-1]
    uri = to_file_uri(str(other))
    cover = home.repo().get_by_path(uri).cover_path
    assert home.repo().update_manual_focal(uri, "0.2000,0.5000", cover)
    assert card(home, other)[0] == "red"
    before_urls = {v: card(home, v)[1] for v in videos}
    home.images(lambda _url: jpeg("blue"))
    assert rescrape(home, hit)["success"]
    wall, _, row = card(home, other)
    stat = Path(uri_to_fs_path(cover)).stat()
    assert (wall, row.crop_mode, home.repo().get_cover_sig(uri)) == ("blue", "auto", (stat.st_mtime_ns, stat.st_size))
    for v in videos:
        new_url = card(home, v)[1]
        assert new_url != before_urls[v]
        assert color_of(home.client.get(new_url).content) == "blue"


def test_failed_download_keeps_own_artwork(home):
    home.config(external_manager="jellyfin")
    video = home.old_film()
    mine = {f"SONE-205{tail}.jpg": jpeg(color) for tail, color in (("-fanart", "green"), ("-poster", "blue"))}
    for name, data in mine.items():
        (video.parent / name).write_bytes(data)
    home.images(lambda _url: 404)
    result = rescrape(home, video)
    assert (result["success"], result["cover_written"]) == (True, False)
    assert {name: (video.parent / name).read_bytes() for name in mine} == mine


def test_same_image_under_new_name_still_gets_autofocus(home):
    """無碼片的封面原本是 folder.jpg，重刮抓回同一張、存成影片同名 → 自動對焦點被入庫清掉，要補排。"""
    home.config()
    video = home.film(home.lib / "SONE-205.mp4")
    folder_jpg = home.lib / "folder.jpg"
    folder_jpg.write_bytes(jpeg("red"))
    uri, cover = to_file_uri(str(video)), to_file_uri(str(folder_jpg))
    home.repo().upsert(Video(path=uri, number="SONE-205", maker="10musume", cover_path=cover))
    assert home.repo().update_auto_focal(uri, "0.3000,0.5000", cover)
    home.sources(javbus=lambda n: models.Video(
        number=n, title="新", maker="10musume", source="javbus", cover_url="https://t/c.jpg"))
    home.images(lambda _url: jpeg("red"))
    assert rescrape(home, video)["cover_written"]
    row = card(home, video)[2]
    assert (row.cover_path, row.auto_focal) == (to_file_uri(str(video.with_suffix(".jpg"))), "")
    assert ("focal", uri) in home.jobs


@pytest.mark.parametrize("source", ["download", "upload"])
def test_organize_cover_never_writes_into_the_old_file(home, tmp_path, source):
    """舊封面是自己另一張圖的硬連結 → 整理換封面，那張圖不變（先寫暫存檔再換上去，寫到一半失敗也傷不到舊圖）。"""
    home.config(create_folder=False, filename_format="{num}")
    video = home.film(home.lib / "SONE-205.mp4")
    mine, cover = home.lib / "mine.jpg", video.with_suffix(".jpg")
    mine.write_bytes(jpeg("red"))
    cover.hardlink_to(mine)
    home.images(lambda _url: jpeg("blue"))
    upload = tmp_path / "upload.jpg"
    upload.write_bytes(jpeg("blue"))
    meta = {"number": "SONE-205", "title": "新", "cover": "https://t/c.jpg"}
    config = {"create_folder": False, "filename_format": "{num}"}
    assert organize_file(str(video), meta, config, uploaded_cover=str(upload) if source == "upload" else None)["cover_path"]
    assert (color_of(cover), color_of(mine)) == ("blue", "red")


def test_readonly_cover_saved_but_nfo_failed(home, tmp_path):
    """唯讀片重刮，新封面存好了、NFO 寫不進 → 說失敗，但牆上已是新圖、裁切回自動，並告訴畫面封面換了。"""
    video, cover = readonly_film(home, tmp_path)
    assert card(home, video)[0] == "red"
    [nfo] = cover.parent.glob("*.nfo")
    nfo.chmod(0o444)
    home.images(lambda _url: jpeg("blue"))
    body = {"file_path": to_file_uri(str(video)), "number": "SONE-205", "mode": "refresh_full",
            "overwrite_existing": True, "readonly_action": "rescrape"}
    result = home.client.post("/api/enrich-single", json=body).json()
    wall, _, row = card(home, video)
    assert (result["success"], result["cover_written"], wall, row.crop_mode) == (False, True, "blue", "auto")


def poster_of(cover, color_left, color_right):
    """海報裁到封面的哪一邊。"""
    return "左" if color_of(cover) == color_left else "右" if color_of(cover) == color_right else "中"


@pytest.mark.parametrize("route", ["rescrape", "organize"])
def test_same_image_keeps_the_media_server_poster_crop(home, route):
    """媒體伺服器模式手動裁過 → 抓回同一張圖，-poster 也照手動的位置，不變回自動裁切。"""
    from io import BytesIO

    from PIL import Image
    im = Image.new("RGB", (800, 538), "red")
    im.paste("blue", (400, 0, 800, 538))
    buf = BytesIO()
    im.save(buf, "JPEG")
    home.config(external_manager="jellyfin", create_folder=False, filename_format="{num}")
    home.images(lambda _url: buf.getvalue())
    video = home.film(home.lib / "SONE-205.mp4")
    organize(home, video)
    poster = home.lib / "SONE-205-poster.jpg"
    uri = to_file_uri(str(video))
    body = {"path": uri, "focal": "0.1000,0.5000", "expected_cover_path": home.repo().get_by_path(uri).cover_path}
    assert home.client.post("/api/showcase/video/save-focal", json=body).json()["poster"]["status"] == "updated"
    assert poster_of(poster, "red", "blue") == "左"
    organize(home, video) if route == "organize" else rescrape(home, video)
    assert home.repo().get_by_path(uri).crop_mode == "manual"
    assert poster_of(poster, "red", "blue") == "左"


def test_cover_changed_but_ingest_failed_drops_old_thumb(home, monkeypatch):
    """原地重新整理換了封面、入庫失敗、這片又沒記過簽章 → 牆上也不能停在舊圖（更新片庫救不回來）。"""
    home.config(create_folder=False, filename_format="{num}")
    video = home.old_film()
    assert screen(home)[0] == "red"
    home.images(lambda _url: jpeg("blue"))

    def locked(*_args, **_kw):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as m:
        m.setattr(VideoRepository, "repath", locked)
        m.setattr(VideoRepository, "upsert", locked)
        organize(home, video)
    assert screen(home)[0] == "blue"


def test_shared_cover_is_found_whatever_the_case(home):
    """Windows 上 Sone-205.MP4 和 SONE-205.mkv 共用同一張圖，兩張卡記的大小寫不同 → 找得到另一張。"""
    for name, cover in (("Sone-205.MP4", "Sone-205.jpg"), ("SONE-205.mkv", "SONE-205.jpg"), ("x.mp4", "別張.jpg")):
        home.repo().upsert(Video(path=f"file:///c/{name}", number="SONE-205", cover_path=f"file:///c/{cover}"))  # path-contract-ok
    found = home.repo().get_by_cover_paths(["file:///c/SONE-205.jpg"])
    assert sorted(v.path.rsplit("/", 1)[1] for v in found) == ["SONE-205.mkv", "Sone-205.MP4"]


@pytest.mark.parametrize("held_for, wall", [(2, "blue"), (99, "red")])
def test_thumb_in_use_while_cover_changes(home, monkeypatch, held_for, wall):
    """換封面時縮圖剛好被開著（Windows 刪不掉）→ 等一下就清掉；一直不放的，放開後按更新片庫就是新圖。"""
    from pathlib import Path as P
    home.config()
    video = home.old_film()
    assert card(home, video)[0] == "red"
    real, tries = P.unlink, []

    def busy(path, *args, **kw):
        if path.suffix == ".webp":
            tries.append(True)
            if len(tries) <= held_for:
                raise PermissionError(13, "in use")
        return real(path, *args, **kw)

    url = card(home, video)[1]
    home.images(lambda _url: jpeg("blue"))
    with monkeypatch.context() as m:
        m.setattr(P, "unlink", busy)
        assert rescrape(home, video)["success"]
        got, new_url, row = card(home, video)
    assert (got, row.crop_mode, new_url != url) == (wall, "auto", True)
    home.client.get("/api/gallery/generate")
    assert card(home, video)[0] == "blue"


def test_kept_shared_cover_leaves_own_poster_alone(home):
    """兩個版本共用封面、手動裁過、自己放了海報 → 重新整理沿用那張封面時，海報一個位元組都不動。"""
    home.config(external_manager="jellyfin", create_folder=False, filename_format="{num}")
    home.images(lambda _url: jpeg("red"))
    mp4 = home.film(home.lib / "SONE-205.mp4")
    organize(home, mp4)
    home.film(home.lib / "SONE-205.mkv", size=11)
    home.client.get("/api/gallery/generate")
    uri = to_file_uri(str(mp4))
    assert home.repo().update_manual_focal(uri, "0.1000,0.5000", home.repo().get_by_path(uri).cover_path)
    poster = home.lib / "SONE-205-poster.jpg"
    poster.write_bytes(jpeg("green", (400, 600)))
    mine = poster.read_bytes()
    organize(home, mp4)
    assert poster.read_bytes() == mine
    assert home.repo().get_by_path(uri).crop_mode == "manual"


@pytest.mark.parametrize("how", ["rescrape", "fill", "batch"])
@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_cover_replaced_by_hand_shows_up_after_any_fill(home, tmp_path, readonly, how):
    """自己在檔案總管換了封面檔，再補資料或重刮（網站抓不到圖）→ 牆上跟著換成自己那張，裁切照留。"""
    home.config()
    if readonly:
        video, cover = readonly_film(home, tmp_path)
    else:
        video = home.old_film()
        cover = video.with_suffix(".jpg")
    assert card(home, video)[0] == "red"
    cover.write_bytes(jpeg("green"))
    home.images(lambda _url: 404)
    item = {"file_path": to_file_uri(str(video)), "number": "SONE-205"}
    if how == "batch":
        done = home.client.post("/api/batch-enrich", json={"items": [item], "mode": "refresh_full", "overwrite_existing": True}).text
        assert '"success": 1' in done, done
    else:
        rescraping = how == "rescrape"
        body = {**item, "mode": "refresh_full" if rescraping else "fill_missing", "overwrite_existing": rescraping,
                "readonly_action": "rescrape" if rescraping else "ingest"}
        assert home.client.post("/api/enrich-single", json=body).json()["success"]
    wall, _, row = card(home, video)
    assert (wall, row.crop_mode) == ("green", "manual")
