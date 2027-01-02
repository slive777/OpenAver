"""235c-T3：標籤在寫 NFO 的那一刻重讀；NFO 與片庫卡片一致，只加不減。"""
import asyncio
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from _app_sandbox import jpeg

from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.scrapers.models import Video as ScrapedVideo
from web.app import app

LOCAL = ("127.0.0.1", 50000)


@pytest.fixture
def home(client, app_sandbox):
    lib = app_sandbox.folder("lib")
    state = SimpleNamespace(client=client, app=app_sandbox, lib=lib, during=None)

    def image(url):
        if state.during:
            hook, state.during = state.during, None
            hook()
        return jpeg("blue")

    app_sandbox.images(image)
    app_sandbox.sources(javbus=lambda n: ScrapedVideo(number=n, title="新しい朝", cover_url="https://img.test/c.jpg"))
    app_sandbox.write_config(search={"favorite_folder": str(lib)}, gallery={"min_size_mb": 0})
    state.row = lambda p: app_sandbox.repo().get_by_path(to_file_uri(str(p)))
    return state


def scan(home):
    assert home.client.get("/api/gallery/generate").status_code == 200


def tag(path, name, remove=()):
    resp = TestClient(app, client=LOCAL).post(
        "/api/user-tags", json={"file_path": to_file_uri(str(path)), "add": [name], "remove": list(remove)})
    assert resp.status_code == 200, resp.text


def rescrape(home, path, **extra):
    result = home.client.post("/api/enrich-single", json={
        "file_path": to_file_uri(str(path)), "number": "SONE-205", "mode": "refresh_full",
        "overwrite_existing": True, **extra}).json()
    assert result["success"], result


def nfo_tags(nfo):
    return sorted(e.text for e in ET.parse(nfo).getroot().findall("user_tag"))


def run_auto():
    async def go():
        transport = httpx.ASGITransport(app=app, client=LOCAL)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            await c.post("/api/search/auto-organize/run-now")
            while (await c.get("/api/search/auto-organize/status")).json()["running"]:
                await asyncio.sleep(0.02)
    asyncio.run(go())


@pytest.mark.parametrize("readonly", [False, True])
def test_tag_added_during_download_reaches_nfo(home, tmp_path, readonly):
    home.app.write_config(scraper={"external_manager": "off" if readonly else "emby"})
    folder = home.app.folder("nas", readonly=True) if readonly else home.lib
    video = home.app.film(folder / "SONE-205.mp4")
    scan(home)
    source = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    tag(video, "下載中拿掉的")
    home.during = lambda: tag(video, "下載中貼的", remove=["下載中拿掉的"])
    rescrape(home, video, **({"readonly_action": "rescrape"} if readonly else {}))
    assert home.during is None, "封面沒有下載，插入點沒走到"
    [nfo] = tmp_path.rglob("*.nfo")
    assert (home.row(video).user_tags, nfo_tags(nfo)) == (["下載中貼的"], ["下載中貼的"])
    if readonly:
        assert {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()} == source


def test_auto_organize_keeps_card_tags_in_nfo(home):
    video = home.app.film(home.lib / "SONE-205.mp4")
    scan(home)
    tag(video, "珍藏")
    run_auto()
    [nfo] = home.lib.rglob("*.nfo")
    assert (home.row(nfo.with_suffix(".mp4")).user_tags, nfo_tags(nfo)) == (["珍藏"], ["珍藏"])


@pytest.mark.parametrize("fault", ["raise", "false"])
def test_auto_organize_reports_unwritten_tags_and_goes_on(home, monkeypatch, fault):
    import core.auto_organize as ao
    videos = [home.app.film(home.lib / f"SONE-{n}.mp4") for n in (201, 202, 203)]
    scan(home)
    for video in videos:
        tag(video, "手打")
    real = ao.update_nfo_user_tags

    def broken(nfo, tags, **kw):
        if "SONE-202" not in nfo:
            return real(nfo, tags, **kw)
        if fault == "raise":
            raise OSError("boom")
        return False

    monkeypatch.setattr(ao, "update_nfo_user_tags", broken)
    run_auto()
    got = {r.number: (r.user_tags, nfo_tags(Path(uri_to_local_fs_path(r.path, {})).with_suffix(".nfo")))
           for r in home.app.repo().get_all()}
    done = (["手打"], ["手打"])
    assert got == {"SONE-201": done, "SONE-202": (["手打"], []), "SONE-203": done}
    notes = str(home.client.get("/api/notifications").json())
    assert "標籤沒寫進資料檔" in notes and "SONE-202" in notes


@pytest.mark.parametrize("tracked", [True, False])
def test_hand_tags_in_nfo_survive_rescrape(home, tracked):
    video = home.app.film(home.lib / "a" / "SONE-205.mp4")
    if tracked:
        scan(home)
    nfo = video.with_suffix(".nfo")
    nfo.write_text("<movie><num>SONE-205</num><title>舊</title><user_tag>外部手打</user_tag></movie>", encoding="utf-8")
    rescrape(home, video)
    assert (nfo_tags(nfo), home.row(video).user_tags) == (["外部手打"], ["外部手打"])


def test_tag_with_spaces_does_not_split_in_two(home):
    """AI 貼的標籤前後帶空白 → 重刮後仍是同一個，不會多出一個去掉空白的分身。"""
    video = home.app.film(home.lib / "a" / "SONE-205.mp4", nfo="<num>SONE-205</num><title>舊</title>")
    scan(home)
    tag(video, " 珍藏　")
    rescrape(home, video)
    assert (nfo_tags(video.with_suffix(".nfo")), home.row(video).user_tags) == (["珍藏"], ["珍藏"])


@pytest.mark.parametrize("route", ["auto", "manual"])
def test_tags_left_in_the_destination_nfo_survive(home, route):
    """影片被移出去、資料夾和 NFO 留著 → 整理回來時，那份 NFO 裡的手打標籤要留下。"""
    home.app.write_config(scraper={"create_folder": True, "folder_layers": ["{num}"], "filename_format": "{num}"})
    video = home.app.film(home.lib / "SONE-205.mp4")
    left = home.lib / "SONE-205" / "SONE-205.nfo"
    left.parent.mkdir()
    left.write_text("<movie><num>SONE-205</num><title>舊</title><user_tag>以前手打</user_tag></movie>", encoding="utf-8")
    if route == "auto":
        run_auto()
    else:
        assert home.client.post("/api/scrape-single", json={
            "file_path": str(video), "number": "SONE-205",
            "metadata": {"number": "SONE-205", "title": "新", "user_tags": ["這次的"]}}).json()["success"]
    want = ["以前手打"] if route == "auto" else ["以前手打", "這次的"]
    assert nfo_tags(left) == want
    assert sorted(home.row(left.with_suffix(".mp4")).user_tags) == want


@pytest.mark.parametrize("tracked", [True, False])
def test_tag_saved_while_the_row_is_being_written_is_kept(home, monkeypatch, tracked):
    """補完讀了片庫、還沒寫回去的那一刻貼標籤（NFO 寫不進，只剩片庫這一份）→ 標籤不被蓋掉；本來沒這列的也是。"""
    from core.database import VideoRepository
    video = home.app.film(home.lib / "a" / "SONE-205.mp4", nfo="<num>SONE-205</num><title>舊</title><user_tag>原本的</user_tag>")
    if tracked:
        scan(home)
    video.with_suffix(".nfo").chmod(0o444)
    real, hit = VideoRepository.upsert, []

    def tag_then_upsert(repo, row, *args, **kw):
        if not hit:
            hit.append(True)
            tag(video, "剛貼的")
        return real(repo, row, *args, **kw)

    monkeypatch.setattr(VideoRepository, "upsert", tag_then_upsert)
    home.client.post("/api/enrich-single", json={
        "file_path": to_file_uri(str(video)), "number": "SONE-205", "mode": "refresh_full", "overwrite_existing": True})
    assert hit
    assert sorted(home.row(video).user_tags) == ["剛貼的", "原本的"]


def test_tag_during_auto_organize_is_saved_or_refused(home, monkeypatch):
    """定時整理正把舊卡改成新路徑的那一刻貼標籤 → 說成功就一定還在；不可以說成功又不見。"""
    import threading

    from core.database import VideoRepository
    home.app.write_config(scraper={"create_folder": True})
    video = home.app.film(home.lib / "SONE-205.mp4")
    scan(home)
    tag(video, "原本的")
    answers, threads, inside = [], [], []

    def post():
        resp = TestClient(app, client=LOCAL).post(
            "/api/user-tags", json={"file_path": to_file_uri(str(video)), "add": ["剛貼的"]})
        answers.append(resp.status_code == 200 and resp.json().get("success", True))

    real_repath, real_get = VideoRepository.repath, VideoRepository.get_by_path

    def repath(repo, *args, **kw):
        inside.append(threading.get_ident())
        return real_repath(repo, *args, **kw)

    def get(repo, path):
        row = real_get(repo, path)
        if inside == [threading.get_ident()] and not threads:   # 改路徑那支讀完舊列、還沒寫
            assert row.user_tags == ["原本的"]
            threads.append(threading.Thread(target=post))
            threads[0].start()
            threads[0].join(0.5)
        return row

    monkeypatch.setattr(VideoRepository, "repath", repath)
    monkeypatch.setattr(VideoRepository, "get_by_path", get)
    run_auto()
    threads[0].join(10)
    [new] = home.lib.rglob("*.mp4")
    saved = {t for row in home.app.repo().get_all() for t in row.user_tags}
    assert "原本的" in home.row(new).user_tags
    assert answers and (not answers[0] or "剛貼的" in saved)


def test_tag_removed_while_organizing_stays_removed(home):
    """整理寫好 NFO、還在下載劇照時，把目的地那張卡的標籤拿掉 → 不會被加回來。"""
    home.app.write_config(scraper={"create_folder": True, "folder_layers": ["{num}"], "filename_format": "{num}",
                                   "download_sample_images": True})
    there = home.app.film(home.lib / "SONE-205" / "SONE-205.mp4",
                          nfo="<num>SONE-205</num><title>舊</title><user_tag>要拿掉的</user_tag><user_tag>留著的</user_tag>")
    scan(home)
    there.unlink()   # 影片移走，卡片和 NFO 還在
    video = home.app.film(home.lib / "SONE-205.mp4")
    removed = []

    def image(url):
        if "still" in url and not removed:
            removed.append(True)
            resp = TestClient(app, client=LOCAL).post(
                "/api/user-tags", json={"file_path": to_file_uri(str(there)), "remove": ["要拿掉的"]})
            assert resp.status_code == 200, resp.text
        return jpeg("blue")

    home.app.images(image)
    assert home.client.post("/api/scrape-single", json={"file_path": str(video), "number": "SONE-205", "metadata": {
        "number": "SONE-205", "title": "新", "cover": "https://img.test/c.jpg",
        "sample_images": ["https://img.test/still1.jpg"]}}).json()["success"]
    assert removed, "劇照沒下載，插入點沒走到"
    assert (nfo_tags(there.with_suffix(".nfo")), home.row(there).user_tags) == (["留著的"], ["留著的"])
