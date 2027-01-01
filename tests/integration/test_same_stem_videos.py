"""同主檔名的另一部整理進來：已經有的檔一個都不蓋（235d CD-1）。

從使用者按的端點進去、看磁碟位元組與片庫列。第一部是紅色封面、圖床給藍色，誰蓋誰看得出來。
"""
import asyncio
import io
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.path_utils import to_file_uri
from core.scrapers.models import Actress
from core.scrapers.models import Video as ScrapedVideo
from web.app import app

ACTOR = "三上悠亜"
NAME = "[SONE-205][S1] 新しい朝"
META = {"title": "新しい朝", "actors": [ACTOR], "maker": "S1", "cover": "https://img.test/cover.jpg"}


@pytest.fixture
def home(client, app_sandbox):
    lib = app_sandbox.folder("lib")
    app_sandbox.images(lambda url: jpeg("blue"))
    app_sandbox.sources(javbus=lambda number: ScrapedVideo(
        number=number, title=META["title"], actresses=[Actress(name=ACTOR)], maker="S1", cover_url=META["cover"]))
    app_sandbox.write_config(search={"favorite_folder": str(lib)}, gallery={"min_size_mb": 0})
    return SimpleNamespace(client=client, app=app_sandbox, lib=lib,
                           row=lambda p: app_sandbox.repo().get_by_path(to_file_uri(str(p))))


def _auto_round():
    async def go():
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.post("/api/search/auto-organize/run-now")
            while (await client.get("/api/search/auto-organize/status")).json()["running"]:
                await asyncio.sleep(0.02)
    asyncio.run(go())


def _organize(home, video, route="single", meta=None, **extra):
    if route == "auto":
        return _auto_round()
    body = {"file_path": str(video), "number": "SONE-205", **extra}
    if route != "ai":
        body["metadata"] = {**META, **(meta or {})}
    if route == "batch":
        body["batch_remaining"] = 1
    return home.client.post("/api/scrape-single", json=body).json()


def _newcomer(home, name="SONE-205.mkv"):
    (home.lib / name).write_bytes(b"second")
    return home.lib / name


def _first_film(home, manager="off", num="SONE-205", images=None, ext=".mp4", name=NAME):
    """已經整理好、使用者改過的第一部：自己的 NFO、紅色圖。"""
    home.app.write_config(scraper={"external_manager": manager, "video_extensions": [".mp4", ".mkv", ".xyz"]})
    folder = home.lib / ACTOR / "SONE-205"
    folder.mkdir(parents=True)
    video = folder / f"{name}{ext}"
    video.write_bytes(b"first")
    video.with_suffix(".nfo").write_text(
        f"<movie><title>我手改的片名</title><num>{num}</num><user_tag>舊標籤</user_tag></movie>", encoding="utf-8")
    if images is None:
        images = [".jpg"] if manager == "off" else ["-fanart.jpg", "-poster.jpg"]
    for tail in images:
        (folder / f"{name}{tail}").write_bytes(jpeg("red", (400, 600) if "poster" in tail else (800, 538)))
    home.app.repo().upsert(Video(path=to_file_uri(str(video)), number=num, title="我手改的片名"))
    return folder, video


def _snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("route, manager, ext, images", [
    *[(route, manager, ".mp4", None) for route in ("single", "batch", "ai", "auto") for manager in ("off", "jellyfin")],
    ("single", "off", ".xyz", None),                  # 使用者自訂副檔名
    ("single", "off", ".mp4", ["-fanart.jpg"]),       # 任一格式的封面都算有
    ("single", "jellyfin", ".mp4", ["-poster.jpg"]),  # 沿用既有封面時不產圖
    ("single", "jellyfin", ".mp4", ["-fanart.jpg"]),
    ("upload", "off", ".mp4", None),
])
def test_second_extension_keeps_files(home, route, manager, ext, images):
    folder, _ = _first_film(home, manager, ext=ext, images=images)
    before = _snapshot(folder)
    mkv = _newcomer(home)
    if route == "upload":
        token = home.client.post("/api/scrape-cover/upload", files={
            "file": ("a.jpg", io.BytesIO(jpeg("green")), "image/jpeg")}).json()["token"]
        result = _organize(home, mkv, meta={"manual_entry": True}, cover_upload_token=token)
    else:
        result = _organize(home, mkv, route)

    assert _snapshot(folder) == {**before, f"{NAME}.mkv": b"second"}
    assert home.row(folder / f"{NAME}.mkv").title == "我手改的片名"
    if result is not None:
        assert result["reused_existing"] is True and "shared_with" not in result
        assert Path(result["cover_path"]).name in before


def test_missing_cover_is_filled_and_old_tags_stay(home):
    """缺的才補；新來那部帶標籤時，原 NFO 的標籤不會被整組換掉。"""
    folder, _ = _first_film(home, images=[])
    _organize(home, _newcomer(home), meta={"user_tags": ["新標籤"]})
    assert color_of(folder / f"{NAME}.jpg") == "blue"
    root = ET.parse(folder / f"{NAME}.nfo").getroot()
    assert root.findtext("title") == "我手改的片名" and "舊標籤" in [t.text for t in root.findall("user_tag")]


@pytest.mark.parametrize("route", ["single", "ai"])
def test_in_place_with_sibling_keeps_files(home, route):
    """檔名本來就是正典名、旁邊是整理好的另一部：原地整理也一個檔都不蓋。"""
    folder, _ = _first_film(home, name="SONE-205")
    (folder / "SONE-205.mkv").write_bytes(b"second")
    home.app.write_config(scraper={"create_folder": False, "filename_format": "{num}"})
    before = _snapshot(folder)
    result = _organize(home, folder / "SONE-205.mkv", route)
    assert _snapshot(folder) == before
    assert result["reused_existing"] is True and "shared_with" not in result


@pytest.mark.parametrize("route, num, title_only, in_place", [
    ("single", "ABC-001", False, False), ("auto", "ABC-001", False, False), ("single", "", True, False),
    ("single", "ABC-001", False, True)])
def test_other_film_stays_put(home, route, num, title_only, in_place):
    """檔名範本沒放番號：別部片（或認不出番號）剛好同名 → 回重複，整夾原樣。"""
    folder, video = _first_film(home, num=num, name="新しい朝")
    home.app.write_config(scraper={"filename_format": "{title}", "folder_layers": ["{actor}", "SONE-205"],
                                   "create_folder": not in_place})
    if title_only:
        video.with_suffix(".nfo").unlink()
        home.app.repo().upsert(Video(path=to_file_uri(str(video)), number=None, title="x"))
    before = _snapshot(folder)
    if in_place:
        (folder / "新しい朝.mkv").write_bytes(b"second")
        mkv, before = folder / "新しい朝.mkv", _snapshot(folder)
    else:
        mkv = _newcomer(home)
    result = _organize(home, mkv, route)
    assert _snapshot(folder) == before and mkv.read_bytes() == b"second"
    if result is not None:
        assert result["duplicate"] is True


@pytest.mark.parametrize("sibling", [None, f"{NAME}-cd1.mkv", f"{NAME}-4K.mkv"])
def test_redo_still_overwrites(home, sibling):
    """「重新整理這部」照舊覆寫；主幹加了後綴的另一部不算共用。"""
    folder, video = _first_film(home)
    if sibling is None:   # 沒有共用者的原地重做
        home.app.write_config(scraper={"create_folder": False})
        _organize(home, video)
    else:                          # 資料夾裡只有加後綴的那部，新整理一部進來
        video.rename(folder / sibling)
        _organize(home, _newcomer(home))
    assert ET.parse(folder / f"{NAME}.nfo").getroot().findtext("title") != "我手改的片名"
    assert color_of(folder / f"{NAME}.jpg") == "blue"


@pytest.mark.parametrize("own_cover", [False, True])
def test_only_image_cover_stays_on_both_cards(home, own_cover):
    """第一部的封面是「夾裡唯一的圖」：牆上不換、手動裁切不重設；正典檔名後來有圖就不覆蓋。"""
    folder, video = _first_film(home, images=[])
    (folder / "SONE-205pl.jpg").write_bytes(jpeg("red"))
    home.client.get("/api/gallery/generate")
    uri = to_file_uri(str(video))
    home.client.post("/api/showcase/video/save-focal",
                     json={"path": uri, "focal": "0.2,0.3", "expected_cover_path": home.row(video).cover_path})
    if own_cover:
        (folder / f"{NAME}.jpg").write_bytes(jpeg("green"))

    _organize(home, _newcomer(home))
    home.client.get("/api/gallery/generate")

    first, second = home.row(video), home.row(folder / f"{NAME}.mkv")
    assert first.cover_path == second.cover_path == to_file_uri(str(folder / f"{NAME}.jpg"))
    assert color_of(folder / f"{NAME}.jpg") == ("green" if own_cover else "red")
    assert color_of(folder / "SONE-205pl.jpg") == "red"
    assert (first.crop_mode, first.auto_focal) == ("manual", "0.2000,0.3000")


def test_reused_generic_cover_keeps_crop_after_nfo_change(home):
    """Jellyfin、第一部封面是 folder.jpg＋手動裁切：整理第二部後 NFO 變動再更新片庫，牆上不換。"""
    folder, video = _first_film(home, "jellyfin", images=[])
    (folder / "folder.jpg").write_bytes(jpeg("red"))
    home.client.get("/api/gallery/generate")
    home.client.post("/api/showcase/video/save-focal", json={
        "path": to_file_uri(str(video)), "focal": "0.2,0.3", "expected_cover_path": home.row(video).cover_path})

    _organize(home, _newcomer(home))
    nfo = folder / f"{NAME}.nfo"
    os.utime(nfo, (nfo.stat().st_mtime + 60,) * 2)
    home.client.get("/api/gallery/generate")

    row = home.row(video)
    assert (row.cover_path, row.crop_mode, row.auto_focal) == (
        to_file_uri(str(folder / "folder.jpg")), "manual", "0.2000,0.3000")


@pytest.mark.parametrize("ext, tags", [(".jpg", 3), (".png", 0)])
def test_new_nfo_only_points_at_existing_jpg(home, ext, tags):
    """共用、只有封面沒 NFO：新寫的 NFO 不寫指不到檔的圖片標籤。"""
    folder, video = _first_film(home, images=[])
    video.with_suffix(".nfo").unlink()
    (folder / f"{NAME}{ext}").write_bytes(jpeg("red"))
    _organize(home, _newcomer(home))
    root = ET.parse(folder / f"{NAME}.nfo").getroot()
    named = [root.findtext(tag) for tag in ("poster", "thumb", "fanart") if root.find(tag) is not None]
    assert named == [f"{NAME}.jpg"] * tags
