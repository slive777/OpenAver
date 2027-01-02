"""整理做完之後，磁碟與片庫長怎樣（235 安全網）。

一律從使用者按的端點進去、用新安裝的預設設定（`app_sandbox`）、最後看檔案／NFO／片庫讀回來的值。
另外只換掉臉部偵測那個外部行程；不換產品內部函式，搬家不該讓這裡變紅。
"""
import asyncio
import errno
import os
import shutil
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from _app_sandbox import color_of, jpeg

from core.database import ActressRepository, Video, WishlistRepository
from core.database import Actress as FavoriteActress
from core.focal import worker as focal_worker
from core.focal.subprocess_runner import RunnerOutcome
from core.gallery_scanner import VideoScanner
from core.path_utils import to_file_uri
from core.scrapers.models import Actress
from core.scrapers.models import Video as ScrapedVideo
from web.app import app

FIXTURES = Path(__file__).parents[1] / "fixtures"
ACTOR = "三上悠亜"
UNCENSORED_MAKER = "10musume"
NAME = "[SONE-205][S1] 新しい朝"   # 預設檔名格式 [{num}][{maker}] {title}{suffix}
META = {
    "title": "新しい朝", "actors": [ACTOR], "tags": ["單體作品"], "maker": "S1", "date": "2024-01-15",
    "series": "朝シリーズ", "url": "https://site.test/SONE-205", "cover": "https://img.test/cover.jpg",
}
FACE = jpeg("red")   # 圖床上的封面，只有這張認得出臉


@pytest.fixture
def home(client, app_sandbox, monkeypatch):
    """一個片庫資料夾 lib；圖床什麼都有，除了 down 列的網址（None＝連不上，404＝沒這張）。"""
    lib, down = app_sandbox.folder("lib"), {}
    app_sandbox.images(lambda url: down.get(url, FACE))

    def fake_detect(image, *_a, **_kw):   # 臉部偵測是另一個行程
        found = Path(image).read_bytes() == FACE
        return RunnerOutcome("FOUND", (0.25, 0.5)) if found else RunnerOutcome("NO_FACE")

    monkeypatch.setattr(focal_worker, "run_detection", fake_detect)

    def organize(path, number="SONE-205", **meta):
        resp = client.post("/api/scrape-single", json={
            "file_path": str(path), "number": number, "metadata": {**META, **meta}})
        assert resp.status_code == 200, resp.text
        return resp.json()

    return SimpleNamespace(
        lib=lib, client=client, down=down, organize=organize,
        put=lambda rel, data: _put(lib / rel, data),
        tree=lambda: {p.relative_to(lib).as_posix() for p in lib.rglob("*") if p.is_file()},
        row=lambda path: app_sandbox.repo().get_by_path(to_file_uri(str(path))),
    )


def _put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _nfo(path):
    return ET.parse(path).getroot()


@pytest.mark.parametrize("manager, images", [
    ("off", [".jpg"]),
    ("emby", ["-fanart.jpg", "-poster.jpg"]),
    ("kodi", ["-fanart.jpg", "-poster.jpg"]),
])
def test_default_organize_takes_video_with_its_own_subtitles(home, app_sandbox, manager, images):
    """按「整理」→ 影片、四種字幕一起進「女優／番號」夾並改名；旁邊別部片的檔一個都不動；NFO 指的海報真的在。"""
    app_sandbox.write_config(scraper={"external_manager": manager, "actor_avatars": True})
    ActressRepository(app_sandbox.db_path).save(FavoriteActress(name=ACTOR))   # 收藏過、本機已有她的照片
    _put(app_sandbox.root / "Gfriends" / f"{ACTOR}.jpg", jpeg("green"))
    video = home.put("SONE-205.mp4", b"the movie")
    subtitles = [".srt", ".cht.SrT", ".ASS", ".SSA"]
    for ext in subtitles:
        home.put(f"SONE-205{ext}", ext.encode())
    neighbours = {"SONE-2050.mp4", "SONE-2050.srt", "SONE-2050.SRT", "SONE-2050.cht.srt", "SONE-2050.nfo", "SONE-205.extra.mp4", "SONE-205.extra.SRT"}
    for name in neighbours:
        home.put(name, b"other film")

    result = home.organize(video)

    assert result["success"] is True, result
    folder = home.lib / ACTOR / "SONE-205"
    moved = {f"{NAME}{ext}" for ext in [".mp4", ".nfo", *subtitles, *images]}
    if manager != "off":   # 女優頭像只有 Emby／Kodi 要
        moved.add(f".actors/{ACTOR}.jpg")
    assert home.tree() == neighbours | {f"{ACTOR}/SONE-205/{name}" for name in moved}
    assert (folder / f"{NAME}.mp4").read_bytes() == b"the movie"
    assert {ext: (folder / f"{NAME}{ext}").read_bytes() for ext in subtitles} == {e: e.encode() for e in subtitles}
    nfo = _nfo(result["nfo_path"])
    assert nfo.findtext("set/name") == "朝シリーズ"
    assert "中文字幕" in [t.text for t in nfo.findall("tag")]
    assert (folder / nfo.findtext("poster")).is_file()
    assert (folder / nfo.findtext("fanart")).is_file()
    if manager != "off":
        assert color_of(folder / ".actors" / f"{ACTOR}.jpg") == "green"


def test_disk_full_halfway_across_disks_keeps_the_original(home, monkeypatch):
    """目的資料夾在另一顆磁碟、複製到一半空間滿了 → 說整理失敗，原本的影片和字幕完整留在原處。"""
    video = home.put("SONE-205.mp4", b"the whole movie")
    subtitle = home.put("SONE-205.srt", b"s")
    real_replace = os.replace

    def other_disk(src, dst):
        if str(src) == str(video):
            raise OSError(errno.EXDEV, "cross-device link")
        real_replace(src, dst)

    def disk_full(_src, dst, **_kw):
        Path(dst).write_bytes(b"the wh")
        raise OSError(errno.ENOSPC, "no space left")

    monkeypatch.setattr(os, "replace", other_disk)
    monkeypatch.setattr(shutil, "copy2", disk_full)

    assert home.organize(video)["success"] is False
    assert (video.read_bytes(), subtitle.read_bytes()) == (b"the whole movie", b"s")


def test_folders_and_names_follow_settings_and_translation(home, app_sandbox):
    """設「片商／女優／番號」三層、片名已翻好、站上沒女優 → 三層都建、沒女優那層叫「未知女優」並提示；檔名與 NFO 用翻好的片名，斜線不會多切一層。"""
    app_sandbox.write_config(scraper={"folder_layers": ["{maker}", "{actor}", "{num}"]})
    result = home.organize(
        home.put("SONE-205.mp4", b"v"), title="夜/朝", translated_title="夜/晨", actors=[])

    assert result["success"] is True, result
    assert Path(result["new_filename"]).relative_to(home.lib).as_posix() == (
        "S1/未知女優/SONE-205/[SONE-205][S1] 夜 晨.mp4")
    assert Path(result["new_filename"]).read_bytes() == b"v"
    assert result["used_fallbacks"] == ["女優"]
    nfo = _nfo(result["nfo_path"])
    assert (nfo.findtext("title"), nfo.findtext("originaltitle")) == ("[SONE-205]夜/晨", "夜/朝")


def test_one_broken_still_does_not_cost_the_others(home, app_sandbox):
    """開著「下載劇照」、其中一張抓不到 → 其他張照樣下載，自己放的那張不被蓋掉，整理仍成功。"""
    app_sandbox.write_config(scraper={"download_sample_images": True})
    stills = [f"https://img.test/still{i}.jpg" for i in (1, 2, 3, 4)]
    home.down[stills[1]] = 404
    mine = home.put(f"{ACTOR}/SONE-205/extrafanart/fanart3.jpg", b"my own picture")

    result = home.organize(home.put("SONE-205.mp4", b"v"), sample_images=stills)

    assert result["success"] is True, result
    assert {p.name for p in mine.parent.iterdir()} == {"fanart1.jpg", "fanart3.jpg", "fanart4.jpg"}
    assert mine.read_bytes() == b"my own picture"


def test_organized_film_is_still_the_same_card(home, app_sandbox):
    """片庫裡已有的片按「整理」→ 影片牆還是那一張卡：加入時間、手貼標籤、精選都在，NFO 也寫了標籤，不會多一張空卡。"""
    video = home.put("SONE-205.mp4", b"v")
    repo = app_sandbox.repo()
    uri = to_file_uri(str(video))
    repo.upsert(Video(path=uri, number="SONE-205", title="old"))
    repo.update_user_tags(uri, ["想再看"])
    repo.set_user_rating(uri, 3)
    before = repo.get_by_path(uri)

    result = home.organize(video)

    assert result["db_sync_status"] == "synced", result
    wall = home.client.get("/api/showcase/videos?for=web").json()["videos"]
    assert [(c["path"], c["user_tags"], c["user_rating"], c["has_nfo"]) for c in wall] == [
        (to_file_uri(result["new_filename"]), ["想再看"], 3, True)]
    after = home.row(result["new_filename"])
    assert (after.id, after.created_at) == (before.id, before.created_at)
    nfo = _nfo(result["nfo_path"])
    assert [t.text for t in nfo.findall("user_tag")] == ["想再看"]
    assert [t.text for t in nfo.findall("tag")] == ["單體作品"]


def _auto_round(levels=None):
    """按「立刻執行一次」、等它跑完，回這一輪留下的通知 {標題: 內容}；levels 有給就順便填層級。"""
    async def go():
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await client.delete("/api/notifications")
            assert (await client.post("/api/search/auto-organize/run-now")).json()["success"] is True
            while (await client.get("/api/search/auto-organize/status")).json()["running"]:
                await asyncio.sleep(0.02)
            items = (await client.get("/api/notifications")).json()["items"]
            await client.delete("/api/notifications")
            if levels is not None:
                levels.update({n["title_key"]: n["level"] for n in items})
            return {n["title_key"]: n["message"] for n in items}
    return asyncio.run(go())


@pytest.fixture
def inbox(home, app_sandbox):
    """待整理資料夾（在片庫裡），站上只開 JavBus：ABC-404 查不到，ABC-500 的封面連不上，ABC-100 是無碼片。"""
    def search(number):
        if number == "ABC-404":
            return None
        maker = UNCENSORED_MAKER if number == "ABC-100" else "S1"
        return ScrapedVideo(number=number, title="新しい朝", actresses=[Actress(name=ACTOR)], maker=maker,
                            date="2024-01-15", cover_url=f"https://img.test/{number}.jpg")

    app_sandbox.sources(javbus=search)
    app_sandbox.write_config(search={"favorite_folder": str(home.lib / "inbox")}, gallery={"min_size_mb": 1})
    home.down["https://img.test/ABC-500.jpg"] = None
    return home


@pytest.mark.parametrize("why", ["read_only_source", "nothing_found"])
def test_refused_organize_touches_nothing(inbox, app_sandbox, why):
    """唯讀來源的片按「整理」（畫面會把查到的資料一起送來）、或站上查不到 → 說沒成功，一個檔都不動。"""
    files = {"ABC-404.mp4": b"v", "ABC-404.srt": b"s"}
    for rel, data in files.items():
        inbox.put(rel, data)
    body = {"file_path": str(inbox.lib / "ABC-404.mp4"), "number": "ABC-404"}
    if why == "read_only_source":
        app_sandbox.write_config(gallery={"directories": [{"path": str(inbox.lib), "readonly": True}]})
        body["metadata"] = META

    assert inbox.client.post("/api/scrape-single", json=body).json()["success"] is False
    assert {rel: (inbox.lib / rel).read_bytes() for rel in inbox.tree()} == files


def test_auto_round_says_what_was_not_written(inbox, app_sandbox):
    """定時整理寫不出資料檔、標籤沒寫進（共用的資料檔唯讀）→ 通知列出番號、算警告。"""
    (inbox.lib / f"inbox/{ACTOR}/ABC-001/[ABC-001][S1] 新しい朝.nfo").mkdir(parents=True)   # 同名資料夾擋住寫入
    first = inbox.put(f"inbox/{ACTOR}/ABC-002/[ABC-002][S1] 新しい朝.mp4", _mb("first copy"))
    shared = first.with_suffix(".nfo")
    shared.write_text("<movie><num>ABC-002</num></movie>", encoding="utf-8")
    shared.chmod(0o444)
    assert not os.access(shared, os.W_OK)
    inbox.put("inbox/ABC-001.mp4", _mb("one"))
    newcomer = inbox.put("inbox/ABC-002.mkv", _mb("two"))
    repo, uri = app_sandbox.repo(), to_file_uri(str(newcomer))
    repo.upsert(Video(path=uri, number="ABC-002", title="x"))
    repo.update_user_tags(uri, ["想再看"])

    levels = {}
    summary = _auto_round(levels)["notif.auto_organize_summary"]

    assert levels["notif.auto_organize_summary"] == "warn", summary
    assert "資料檔沒寫成 1 部、標籤沒寫進資料檔 1 部" in summary
    assert "資料檔沒寫成：ABC-001；標籤沒寫進資料檔（更新片庫後會不見）：ABC-002" in summary


def _mb(text):
    return text.encode() * ((1 << 20) // len(text) + 1)


def test_auto_round_files_what_it_can_and_leaves_the_rest_alone(inbox, app_sandbox):
    """定時整理跑一輪：能整理的進片庫；不該動的（已有 NFO、沒番號、太小、子資料夾、撞名、查不到、失敗）一個 byte 都不變，通知逐一列出。"""
    film = inbox.put("inbox/ABC-001.mp4", _mb("good"))
    repo = app_sandbox.repo()
    repo.upsert(Video(path=to_file_uri(str(film)), number="ABC-001", title="old"))
    repo.update_user_tags(to_file_uri(str(film)), ["想再看"])
    WishlistRepository().add(number="ABC-001", title="bookmark")
    inbox.put("inbox/ABC-500.mp4", _mb("no cover"))
    untouched = {
        "inbox/ABC-002.mp4": _mb("has nfo"), "inbox/ABC-002.nfo": b"<movie><title>mine</title></movie>",
        "inbox/holiday video.mp4": _mb("no number"), "inbox/ABC-800.mp4": b"small ad",
        "inbox/done/ABC-900.mp4": _mb("subfolder"), "inbox/ABC-404.mp4": _mb("unknown"),
        "inbox/ABC-700.mp4": _mb("newcomer"), f"inbox/{ACTOR}/ABC-700/[ABC-700][S1] 新しい朝.mp4": _mb("first copy"),
        "inbox/ABC-601.mp4": _mb("fails 1"), "inbox/ABC-602.mp4": _mb("fails 2"),
        f"inbox/{ACTOR}/ABC-601": b"a file sits where the folder should go", f"inbox/{ACTOR}/ABC-602": b"same",
    }
    for rel, data in untouched.items():
        inbox.put(rel, data)

    notice = _auto_round()

    assert {rel: (inbox.lib / rel).read_bytes() for rel in untouched} == untouched
    filed = [inbox.lib / f"inbox/{ACTOR}/{n}/[{n}][S1] 新しい朝.mp4" for n in ("ABC-001", "ABC-500")]
    assert [p.read_bytes() for p in filed] == [_mb("good"), _mb("no cover")]
    wall = {c["path"]: c["user_tags"] for c in inbox.client.get("/api/showcase/videos?for=web").json()["videos"]}
    assert wall == {to_file_uri(str(filed[0])): ["想再看"], to_file_uri(str(filed[1])): []}
    summary = notice["notif.auto_organize_summary"]
    listed = dict(part.split("：") for part in summary[summary.index("（") + 1:-1].split("；"))
    assert {label: set(numbers.split("、")) for label, numbers in listed.items()} == {
        "新增": {"ABC-001"}, "缺封面": {"ABC-500"}, "目標已存在": {"ABC-700"},
        "失敗": {"ABC-404", "ABC-601", "ABC-602"}}
    assert "ABC-001" in notice["notif.wishlist_auto_removed"]
    assert WishlistRepository().list_all() == []
    # 不歸它管的檔不去問網站（每輪都問會被站方擋）
    assert {number for _site, number in app_sandbox.asked} == {f"ABC-{n}" for n in ("001", "404", "500", "601", "602", "700")}


def _wait(read, seconds=10):
    """等背景工作把結果寫進片庫。"""
    deadline = time.monotonic() + seconds
    while not (value := read()) and time.monotonic() < deadline:
        time.sleep(0.05)
    return value


@pytest.mark.parametrize("route", ["by_hand", "auto_organize"])
def test_filed_film_gets_video_info_and_face_position(inbox, app_sandbox, route):
    """無碼片用「整理」或定時整理進片庫 → 背景補上解析度，也算出臉在封面哪裡（直式海報才不會裁到沒有臉的那半邊）。"""
    app_sandbox.run_jobs = True
    app_sandbox.write_config(gallery={"min_size_mb": 0})
    film = inbox.put("inbox/ABC-100.mkv", (FIXTURES / "media" / "fhd_avc.mkv").read_bytes())
    if route == "by_hand":
        assert inbox.organize(film, number="ABC-100", maker=UNCENSORED_MAKER)["db_sync_status"] == "synced"
    else:
        _auto_round()

    def card():
        [only] = inbox.client.get("/api/showcase/videos?for=web").json()["videos"]
        return only
    _wait(lambda: card()["auto_focal"] and card()["resolution_tier"])
    assert (card()["resolution_tier"], card()["auto_focal"][:4]) == ("FHD", "0.25")


def test_changing_path_to_film_with_another_cover_recomputes_face(home, app_sandbox):
    """「修改影片路徑」換到封面不同的檔 → 臉的位置重算，不沿用舊封面的；手貼標籤跟著走。"""
    old = home.put("a/FC2-PPV-1234567.mp4", b"v")
    home.put("a/FC2-PPV-1234567.jpg", jpeg("blue"))
    new = home.put("b/FC2-PPV-1234567.mkv", b"v2")
    home.put("b/FC2-PPV-1234567.jpg", FACE)
    app_sandbox.run_jobs = True
    repo = app_sandbox.repo()
    row = Video.from_video_info(VideoScanner().scan_file(str(old)))
    repo.upsert(row)
    repo.update_user_tags(row.path, ["想再看"])
    assert repo.update_manual_focal(row.path, "0.0500", expected_cover_path=row.cover_path)

    body = home.client.post("/api/showcase/video/repath", json={
        "path": row.path, "new_path": str(new), "confirm_name_change": False}).json()

    assert body["success"] is True, body
    assert home.row(old) is None
    assert home.row(new).user_tags == ["想再看"]
    assert home.row(new).crop_mode == "auto"
    assert _wait(lambda: home.row(new).auto_focal).startswith("0.25")


def test_changing_path_into_read_only_subfolder_is_refused(home, app_sandbox):
    """片庫裡有一層設成唯讀；「修改影片路徑」指到那裡面 → 拒絕，卡片還是原來那張。"""
    old = to_file_uri(str(home.put("SONE-205.mp4", b"v")))
    inside = home.put("shared/SONE-205.mkv", b"v2")
    app_sandbox.write_config(gallery={"directories": [
        {"path": str(home.lib)}, {"path": str(inside.parent), "readonly": True}]})
    app_sandbox.repo().upsert(Video(path=old, number="SONE-205", title="t"))

    body = home.client.post("/api/showcase/video/repath", json={"path": old, "new_path": str(inside)}).json()

    assert body == {"success": False, "error": "out_of_library"}
    assert [v.path for v in app_sandbox.repo().get_all()] == [old]


def test_outside_library_says_it_will_not_show_up(home, app_sandbox, tmp_path):
    """整理片庫以外的資料夾 → 檔案照樣整理好，但明講「不會出現在瀏覽頁」，片庫也沒有多出卡片。"""
    result = home.organize(_put(tmp_path / "downloads" / "SONE-205.mp4", b"v"))

    assert (result["success"], result["db_sync_status"]) == (True, "not_linked")
    assert Path(result["new_filename"]).read_bytes() == b"v"
    assert app_sandbox.repo().get_all() == []
