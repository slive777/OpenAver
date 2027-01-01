"""掃描端點：按下更新片庫、補齊圖片、缺資料檢查、播放頁之後，使用者看到什麼。

從 HTTP 端點進去，用真檔案、真資料庫（`app_sandbox`）。假裝的只有作業系統層的狀況（斷線的 NAS、Windows）。
"""
import asyncio
import errno
import json
import os
import sys
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote

import pytest
from _app_sandbox import jpeg  # noqa: PLC2701 — tests/ 自己的共用環境
from PIL import Image, ImageChops, ImageStat
from starlette.requests import Request

from core.database import Video, WishlistRepository
from core.path_utils import to_file_uri
from core.platform_info import DSM_PERMISSION_HINT, LINUX_PERMISSION_HINT

needs_unreadable_dirs = pytest.mark.skipif(
    os.name != "posix" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="chmod 000 requires POSIX non-root DAC enforcement",
)
FACE_COVER = Path(__file__).resolve().parents[1] / "fixtures" / "actress_photos" / "wide_offcenter_face.jpg"


def events(client, url="/api/gallery/generate"):
    return [json.loads(line[6:]) for line in client.get(url).text.splitlines() if line.startswith("data: ")]


def update(client):
    """按「更新片庫」，回完成事件。"""
    done = events(client)[-1]
    assert done["type"] == "done", done
    return done


def messages(client):
    return [e.get("message", "") for e in events(client) if e.get("type") == "log"]


def bell(client):
    return client.get("/api/notifications").json()["items"]


def library(app):
    """片庫裡現在有哪些檔名。"""
    return {v.path.rsplit("/", 1)[-1] for v in app.repo().get_all()}


def need_images(client):
    return client.get("/api/gallery/jellyfin-check").json()["data"]["need_update"]


# ── 資料夾讀不到 ──

def test_unreachable_nas_is_not_reported_as_a_missing_folder(client, app_sandbox, monkeypatch):
    """NAS 斷線 → 說「無法存取」並留著卡片；資料夾真的不在 → 說「資料夾不存在」。"""
    folder = app_sandbox.folder("nas")
    app_sandbox.film(folder / "AAA-001.mp4")
    update(client)
    real_stat = os.stat

    def host_down(path, *args, **kwargs):
        if str(path) == str(folder):
            raise OSError(errno.EHOSTDOWN, "Host is down")
        return real_stat(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", host_down)
        down = messages(client)
    assert any(f"無法存取: {folder}" in m for m in down), down
    assert not any("資料夾不存在" in m for m in down), down

    folder.rename(app_sandbox.media / "moved")
    missing = messages(client)
    assert any(f"資料夾不存在: {folder}" in m for m in missing), missing
    assert not any("無法存取" in m for m in missing), missing
    assert library(app_sandbox) == {"AAA-001.mp4"}


@needs_unreadable_dirs
@pytest.mark.parametrize("env, hint", [
    ("OPENAVER_SYNOLOGY", DSM_PERMISSION_HINT), ("OPENAVER_SERVER_ONLY", LINUX_PERMISSION_HINT),
], ids=["synology", "linux_server"])
def test_permission_denied_root_says_how_to_fix_it(client, app_sandbox, monkeypatch, env, hint):
    """根資料夾沒權限 → 講「沒有權限」加上這台機器的解法；子資料夾或別種錯誤只講讀取失敗。卡片都在。"""
    monkeypatch.setenv(env, "1")
    folder = app_sandbox.folder("videos")
    app_sandbox.film(folder / "AAA-001.mp4")
    update(client)

    folder.chmod(0)
    try:
        denied = messages(client)
    finally:
        folder.chmod(0o700)
    assert any("沒有權限" in m and hint in m for m in denied), denied
    assert not any("資料夾不存在" in m for m in denied), denied
    other_hint = {DSM_PERMISSION_HINT, LINUX_PERMISSION_HINT} - {hint}
    assert not any(h in m for m in denied for h in other_hint), denied

    child = folder / "child"
    child.mkdir()
    child.chmod(0)
    try:
        partial = messages(client)
    finally:
        child.chmod(0o700)
    real_scandir = os.scandir

    def long_path(path="."):
        if str(path) == str(folder):
            raise OSError(206, "long path")
        return real_scandir(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "scandir", long_path)
        other = messages(client)
    for said in (partial, other):
        assert any("讀取失敗，跳過刪除偵測" in m for m in said), said
        assert not any("沒有權限" in m for m in said), said
    assert library(app_sandbox) == {"AAA-001.mp4"}


@needs_unreadable_dirs
def test_windows_long_paths_are_listed_when_done(client, app_sandbox, monkeypatch):
    """Windows 上超過 260 字的影片與讀不到的資料夾 → 完成事件列出來；短的（只是沒權限）不列。"""
    folder = app_sandbox.folder("a")
    deep = folder / ("x" * 100) / ("y" * 100) / ("z" * 100)
    film = app_sandbox.film(deep / "AAA-001.mp4")
    app_sandbox.film(folder / "AAA-002.mp4")
    locked = [deep / "locked", folder / "locked"]
    for path in locked:
        path.mkdir()
        path.chmod(0)
    monkeypatch.setattr(sys, "platform", "win32")
    try:
        listed = update(client)["long_paths"]
    finally:
        for path in locked:
            path.chmod(0o700)
    assert sorted(listed) == sorted([str(film), str(locked[0])])


# ── 唯讀資料夾 ──

@needs_unreadable_dirs
def test_readonly_cards_leave_only_when_the_whole_source_was_read(client, app_sandbox):
    """唯讀來源刪了片 → 只有那張卡消失（別的來源不受影響）；有子資料夾讀不到時一張都不刪。"""
    app_sandbox.sources()
    a = app_sandbox.folder("a", readonly=True)
    b = app_sandbox.folder("b", readonly=True)
    gone_a = app_sandbox.film(a / "AAA-001.mp4")
    app_sandbox.film(a / "AAA-002.mp4")
    gone_b = app_sandbox.film(b / "BBB-001.mp4")
    app_sandbox.film(b / "BBB-002.mp4")
    locked = app_sandbox.film(b / "locked/BBB-003.mp4").parent
    update(client)

    gone_a.unlink()
    gone_b.unlink()
    locked.chmod(0)
    try:
        done = update(client)
    finally:
        locked.chmod(0o700)

    assert done["readonly_stats"]["partial"] == 1
    assert library(app_sandbox) == {"AAA-002.mp4", "BBB-001.mp4", "BBB-002.mp4", "BBB-003.mp4"}


def test_one_broken_readonly_source_does_not_stop_the_next(client, app_sandbox):
    """一個唯讀來源整個失敗（輸出夾路徑用不了）→ 說「生成失敗」、通知部分失敗，下一個來源照樣做完。"""
    app_sandbox.sources()
    app_sandbox.write_config(scraper={"external_manager": "jellyfin"})
    bad = app_sandbox.folder("bad", readonly=True, output_path=r"\\nas\out")
    good = app_sandbox.folder("good", readonly=True, output_path=str(app_sandbox.media / "out"))
    app_sandbox.film(bad / "AAA-001.mp4")
    app_sandbox.film(good / "BBB-001.mp4")

    got = events(client)

    assert any(e.get("level") == "error" and "生成失敗" in e["message"] for e in got), got
    stats = got[-1]["readonly_stats"]
    assert (stats["source_errors"], stats["sources"]) == (1, 1)
    assert library(app_sandbox) == {"BBB-001.mp4"}
    assert bell(client)[0]["title_key"] == "notif.scanner_done_with_errors"


def test_unc_readonly_source_is_reported_as_unreachable(client, app_sandbox):
    """唯讀來源是 \\\\server\\share 而這台連不上 → 算「來源無法連線」，不是路徑轉換錯誤。"""
    from core.config import mutate_config
    mutate_config(lambda config: config["gallery"]["directories"].append(
        {"path": r"\\server\share", "readonly": True}))
    assert update(client)["readonly_stats"]["unreachable"] == 1


# ── 中途離開、收尾 ──

def leave_during_update(monkeypatch, leave_at: str):
    """打 /api/gallery/generate，收到 `leave_at` 那一行時使用者離開；回收到的全部內容。

    「伺服器發現人走了」用 starlette 的 `is_disconnected` 假裝：現在實際掛著的 middleware 會吃掉那個訊息。
    """
    from web.app import app
    received, gone = [], []

    async def noticed(_request):
        return bool(gone)

    monkeypatch.setattr(Request, "is_disconnected", noticed)

    async def run():
        asked = []

        async def receive():
            if not asked:
                asked.append(True)
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.Event().wait()

        async def send(message):
            body = message.get("body", b"").decode()
            received.append(body)
            if leave_at in body:
                gone.append(True)
                await asyncio.sleep(1.5)  # 伺服器每 0.5 秒看一次還在不在

        await app({
            "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}, "http_version": "1.1",
            "method": "GET", "scheme": "http", "path": "/api/gallery/generate", "raw_path": b"/api/gallery/generate",
            "root_path": "", "query_string": b"", "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 50000), "server": ("testserver", 80),
        }, receive, send)

    asyncio.run(run())
    return "".join(received)


def test_leaving_midway_stops_the_update(client, app_sandbox, monkeypatch):
    """更新到一半關掉頁面 → 剩下的片和下一個資料夾都不做、離線網頁不產生、通知說取消；補圖數字仍照新片庫算。"""
    app_sandbox.write_config(scraper={"external_manager": "jellyfin"})
    first, second = app_sandbox.folder("a"), app_sandbox.folder("b")
    app_sandbox.film(second / "BBB-000.mp4")
    old = app_sandbox.film(second / "BBB-001.mp4")
    update(client)
    assert need_images(client) == 0
    for i in range(30):
        app_sandbox.film(first / f"AAA-{i:03d}.mp4", cover=jpeg())
    old.unlink()  # 輪到 b 的話這張卡會被清掉
    page = app_sandbox.root / "gallery_output.html"
    page.unlink()

    got = leave_during_update(monkeypatch, "[1/30]")

    assert '"type": "done"' not in got, got
    scanned = library(app_sandbox) - {"BBB-000.mp4", "BBB-001.mp4"}
    assert "BBB-001.mp4" in library(app_sandbox) and 0 < len(scanned) < 30, scanned
    assert not page.exists()
    titles = [n["title_key"] for n in bell(client)]
    assert titles[:2] == ["notif.scanner_cancelled", "notif.scanner_started"]
    assert need_images(client) == len(scanned)


def test_update_queues_face_focus_only_where_it_is_still_missing(client, app_sandbox):
    """無碼片沒有焦點 → 每次更新都排偵測（舊片庫也補得到）；有焦點的、有碼片不排。"""
    folder = app_sandbox.folder("a")
    video = app_sandbox.film(folder / "FC2-1234567.mp4", cover=jpeg())
    app_sandbox.film(folder / "ABC-001.mp4", cover=jpeg())
    uri = to_file_uri(str(video))

    def focal_jobs():
        app_sandbox.jobs.clear()
        update(client)
        return [job for job in app_sandbox.jobs if job[0] == "focal"]

    assert focal_jobs() == [("focal", uri)]
    assert focal_jobs() == [("focal", uri)]  # 檔案沒變
    assert app_sandbox.repo().update_auto_focal(uri, "0.5,0.5", app_sandbox.repo().get_by_path(uri).cover_path)
    assert focal_jobs() == []


def test_update_removes_bookmarks_already_owned(client, app_sandbox):
    """書籤裡的片已經進了片庫 → 更新完移掉書籤並通知一次。"""
    app_sandbox.film(app_sandbox.folder("a") / "ABC-123.mp4")
    WishlistRepository(app_sandbox.db_path).add("ABC-123", title="想要的片")
    before = {n["id"] for n in bell(client)}

    update(client)

    new = [n for n in bell(client) if n["id"] not in before]
    assert [n["title_key"] for n in new].count("notif.wishlist_auto_removed") == 1, new
    assert not WishlistRepository(app_sandbox.db_path).list_all()


# ── 補齊 Jellyfin 圖片 ──

@pytest.mark.parametrize("manager", ["off", "plex"])
def test_images_are_only_filled_for_media_server_users(client, app_sandbox, manager):
    """沒用媒體伺服器（或設定值不認得）→ 不提示、按了也不寫圖；改成 jellyfin 才提示並產生。"""
    app_sandbox.write_config(scraper={"external_manager": manager})
    folder = app_sandbox.folder("a")
    update(client)
    app_sandbox.film(folder / "AAA-001.mp4", cover=jpeg())
    update(client)
    images = [folder / "AAA-001-poster.jpg", folder / "AAA-001-fanart.jpg"]

    assert need_images(client) == 0
    got = events(client, "/api/gallery/jellyfin-update")
    assert [(e["type"], e["updated"]) for e in got] == [("done", 0)]  # 連「需補齊 N 部」都不說
    assert not any(p.exists() for p in images)

    app_sandbox.write_config(scraper={"external_manager": "jellyfin"})
    assert need_images(client) == 1
    assert events(client, "/api/gallery/jellyfin-update")[-1]["updated"] == 1
    assert all(p.exists() for p in images)
    assert need_images(client) == 0

    app_sandbox.write_config(scraper={"external_manager": manager})
    app_sandbox.film(folder / "BBB-001.mp4", cover=jpeg())
    update(client)
    assert need_images(client) == 0


def poster_center(poster: Path, cover: Path) -> float:
    """海報是從封面的哪裡裁下來的（裁窗中心的橫向位置 0–1）。"""
    with Image.open(poster) as p, Image.open(cover) as c:
        p, c = p.convert("L"), c.convert("L")
        best = min(range(c.width - p.width + 1),
                   key=lambda x: ImageStat.Stat(ImageChops.difference(c.crop((x, 0, x + p.width, p.height)), p)).sum[0])
        return (best + p.width / 2) / c.width


def test_filled_poster_follows_the_face_not_the_hand_crop(client, app_sandbox, monkeypatch):
    """手動裁切過的無碼片按補圖 → 海報仍對準臉，資料庫裡的手動裁切不動。"""
    # 真的跑人臉偵測；忙碌的測試機會超過產品的 5 秒上限。raising=False：改名只會讓放寬失效，不會紅。
    monkeypatch.setattr("core.organizer._DETECT_TIMEOUT_S", 60.0, raising=False)
    app_sandbox.write_config(scraper={"external_manager": "jellyfin"})
    folder = app_sandbox.folder("a")
    video = app_sandbox.film(folder / "FC2-1234567.mp4", cover=FACE_COVER.read_bytes())
    update(client)
    uri = to_file_uri(str(video))
    cover = video.with_suffix(".jpg")

    row = app_sandbox.repo().get_by_path(uri)
    body = {"path": uri, "focal": "0.9000,0.5000", "expected_cover_path": row.cover_path}
    assert client.post("/api/showcase/video/save-focal", json=body).json()["success"]

    assert events(client, "/api/gallery/jellyfin-update")[-1]["updated"] == 1

    row = app_sandbox.repo().get_by_path(uri)
    assert (row.auto_focal, row.crop_mode) == ("0.9000,0.5000", "manual")
    assert abs(poster_center(folder / "FC2-1234567-poster.jpg", cover) - 0.31) < 0.08  # 臉在左邊三分之一


# ── 缺資料檢查 ──

def test_missing_check_lists_every_film_that_can_be_filled(client, app_sandbox):
    """缺封面／缺 NFO 分三類、超過 500 部也全列；做過唯讀輸出或查過查不到的不再列。"""
    def row(name, number, **kw):
        return Video(path=to_file_uri(str(app_sandbox.media / name)), number=number, **kw)

    done = {"cover_path": "/covers/x.jpg", "nfo_mtime": 1.0}
    rows = [row(f"v{i}.mp4", f"AAA-{i:04d}") for i in range(600)]
    rows += [
        row("nfo.mp4", "NFO-001", cover_path="/covers/c.jpg"),
        row("cover.mp4", "COV-001", nfo_mtime=1.0),
        row("full.mp4", "FUL-001", **done),
        row("p1.mp4", "PRO-001", output_dir="file:///out", scrape_attempted_at=1.0),
        row("p2.mp4", "PRO-002", output_dir="file:///out"),
        row("t.mp4", "TRY-001", scrape_attempted_at=1.0),
    ]
    app_sandbox.repo().upsert_batch(rows)

    data = client.get("/api/gallery/missing-check").json()["data"]

    counts = (data["missing_both"], data["missing_nfo"], data["missing_cover"], data["total_missing"])
    assert counts == (600, 1, 1, 602)
    category = {item["number"]: item["category"] for item in data["items"]}
    assert len(data["items"]) == 602
    assert (category["AAA-0000"], category["NFO-001"], category["COV-001"]) == ("both", "nfo", "cover")


# ── 自訂頁面、播放頁 ──

def test_number_nobody_has_is_listed_as_missing(client, app_sandbox):
    app_sandbox.sources()
    data = client.post("/api/gallery/generate-from-ids", json={"numbers": ["FAKE-999"]}).json()
    assert (data["success"], data["missing"], data["video_count"]) == (True, ["FAKE-999"], 0)


def test_non_video_file_is_not_served(client, app_sandbox):
    bad = app_sandbox.film(app_sandbox.folder("a") / "test.exe")
    response = client.get(f"/api/gallery/video?path={quote(to_file_uri(str(bad)))}")
    assert response.status_code == 403
    assert "不允許的檔案類型" in response.text


@pytest.mark.parametrize("host, status", [("DiskStation", 416), ("AnotherNAS", 403)])
def test_windows_long_unc_form_is_matched_to_the_share(client, app_sandbox, monkeypatch, host, status):
    """Windows 把網路路徑回成 \\\\?\\UNC\\… → 設定過的分享照播（要超出檔尾的段落得到 416），別台 403。"""
    from core.config import mutate_config
    mutate_config(lambda config: config["gallery"]["directories"].append({"path": r"\\DiskStation\share"}))
    asked = rf"\\{host}\share\a.mp4"
    real_realpath = os.path.realpath
    monkeypatch.setattr(os.path, "realpath", lambda p, **kw: rf"\\?\UNC\{host}\share\a.mp4"
                        if str(p).endswith("a.mp4") else real_realpath(p, **kw))
    monkeypatch.setattr(os.path, "exists", lambda _p: True)
    monkeypatch.setattr(os.path, "getsize", lambda _p: 1024)

    response = client.get(f"/api/gallery/video?path={quote(to_file_uri(asked))}", headers={"Range": "bytes=5000-"})

    assert response.status_code == status


class _Player(HTMLParser):
    """播放頁上使用者拿到的東西：影片標籤、分段按鈕。"""

    def __init__(self, html):
        super().__init__()
        self.video, self.group, self.buttons, self._button = {}, {}, [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "video":
            self.video = attrs
        elif attrs.get("id") == "oa-player-parts":
            self.group = attrs
        elif tag == "button" and self.group:
            self._button = dict(attrs, text="")
            self.buttons.append(self._button)

    def handle_data(self, data):
        if self._button is not None:
            self._button["text"] += data

    def handle_endtag(self, tag):
        if tag == "button":
            self._button = None

    def paths(self):
        return [unquote(url.split("path=", 1)[1]) for url in json.loads(self.video["data-parts"])]


def _films(app, folder, *names):
    """片庫裡照給的順序放幾部同番號的片；回 {檔名: URI}。"""
    uris = {name: to_file_uri(str(app.film(app.folder(folder) / name) if i == 0 else app.film(app.media / folder / name)))
            for i, name in enumerate(names)}
    app.repo().upsert_batch([Video(path=uri, number="ABC-123", title=name) for name, uri in uris.items()])
    return uris


def _play(client, uri):
    response = client.get(f"/api/gallery/player?path={quote(uri)}")
    assert response.status_code == 200
    return response.text


def test_multipart_player_plays_parts_in_order(client, app_sandbox):
    """兩段片（片庫裡 cd2 排在前）→ 從 cd1 開始播、按鈕 cd1 cd2 在影片下方、第一顆亮。"""
    uris = _films(app_sandbox, "videos", "ABC-123-cd2.mp4", "ABC-123-cd1.mp4")
    ordered = [uris["ABC-123-cd1.mp4"], uris["ABC-123-cd2.mp4"]]

    html = _play(client, ordered[0])
    page = _Player(html)

    assert page.paths() == ordered
    assert page.video["src"] == json.loads(page.video["data-parts"])[0]
    assert page.video["data-part-label-template"] == "第 {current}／{total} 段"
    assert (page.group["role"], page.group["aria-label"]) == ("group", "第 1／2 段")
    assert [b["text"] for b in page.buttons] == ["cd1", "cd2"]
    assert [(b["class"], b.get("aria-current")) for b in page.buttons] == [("oa-part is-active", "true"), ("oa-part", None)]
    assert [b["data-i"] for b in page.buttons] == ["0", "1"]
    assert html.index("</video>") < html.index('id="oa-player-parts"')
    assert "/static/js/pages/player.js" in html and "onerror=" in html


def test_names_with_html_characters_cannot_break_the_page(client, app_sandbox):
    """資料夾、檔名帶 " & < > → 頁面不被弄壞，分段網址讀回來還是原路徑。"""
    uris = _films(app_sandbox, 'dir"&<>x', "ABC-123-cd1.mp4", "ABC-123-cd2.mp4")
    assert _Player(_play(client, uris["ABC-123-cd1.mp4"])).paths() == list(uris.values())

    raw = 'test<>&".mp4'
    html = _play(client, to_file_uri(f"C:/videos/{raw}"))
    assert raw not in html
    assert escape(raw) in html


def test_bare_file_next_to_a_cd2_plays_alone(client, app_sandbox):
    """ABC-123.mp4 旁邊只有 ABC-123-cd2.mp4 → 不接續，就是一般播放器。"""
    uris = _films(app_sandbox, "videos", "ABC-123.mp4", "ABC-123-cd2.mp4")

    html = _play(client, uris["ABC-123.mp4"])

    page = _Player(html)
    assert page.video["src"] == f"/api/gallery/video?path={quote(uris['ABC-123.mp4'], safe='')}"
    assert "data-parts" not in page.video and "id" not in page.video and not page.group
    assert "/static/js/pages/player.js" not in html
