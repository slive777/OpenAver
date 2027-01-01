"""更新片庫：沒做完就說沒做完（連不上、有檔讀壞、亂碼檔名）。

從 HTTP 端點進去，用真檔案、真資料庫（`app_sandbox`）。
"""
import json
import os

import pytest

from core.gallery_scanner import VideoScanner


def update(client):
    """按「更新片庫」，回 (完成事件, 這一次的通知)。"""
    *_, last, _ = client.get("/api/gallery/generate").text.split("\n\n")
    return json.loads(last.removeprefix("data: ")), client.get("/api/notifications").json()["items"][0]


def nothing_wrong(done, bell):
    assert done["general_stats"] == {
        "unreachable": 0, "unreachable_names": [], "failed": 0, "bad_names": 0, "bad_name_folders": []}
    assert bell["title_key"] == "notif.scanner_done"


@pytest.mark.parametrize("trouble", [("offline", "unreadable", "bad_name"), ("offline",), ("unreadable",), ("bad_name",)],
                         ids=["all", "offline", "unreadable", "bad_name"])
def test_update_reports_what_it_could_not_do(client, app_sandbox, monkeypatch, trouble):
    a, b, c = app_sandbox.folder("a"), app_sandbox.folder("b"), app_sandbox.folder("c")
    for folder, number in ((a, "AAA-001"), (b, "BBB-001"), (c, "CCC-001")):
        app_sandbox.film(folder / f"{number}.mp4")
    nothing_wrong(*update(client))

    if "offline" in trouble:
        b.rename(app_sandbox.media / "gone")
    if "unreadable" in trouble:
        app_sandbox.film(a / "AAA-002.mp4")  # 新檔才會重掃
        real = VideoScanner.scan_file

        def broken(self, path, *args):
            if "AAA-002" in str(path):
                raise OSError("讀壞")
            return real(self, path, *args)
        monkeypatch.setattr(VideoScanner, "scan_file", broken)
    if "bad_name" in trouble:
        with open(os.fsencode(str(c)) + b"/BAD-\xff.mp4", "wb") as f:
            f.write(b"v" * 10)

    done, bell = update(client)

    offline, unreadable, bad = (int(k in trouble) for k in ("offline", "unreadable", "bad_name"))
    assert done["general_stats"] == {
        "unreachable": offline, "unreachable_names": [str(b)] * offline,
        "failed": unreadable,
        "bad_names": bad, "bad_name_folders": [str(c)] * bad,
    }
    assert bell["title_key"] == "notif.scanner_done_with_errors"
    assert ("1 個資料夾連不上" in bell["message"]) is bool(offline)
    assert ("1 部失敗" in bell["message"]) is bool(unreadable)
    assert ("1 個檔名是亂碼" in bell["message"]) is bool(bad)


def test_empty_mount_is_reported(client, app_sandbox):
    """掛載點還在、裡面清空 → 說連不上、卡片不動；剛加進來的空資料夾不算。"""
    a, b = app_sandbox.folder("a"), app_sandbox.folder("b")
    app_sandbox.film(a / "AAA-001.mp4")
    video = app_sandbox.film(b / "BBB-001.mp4")
    update(client)

    app_sandbox.folder("new")
    nothing_wrong(*update(client))

    video.rename(app_sandbox.media / "unmounted.mp4")
    done, bell = update(client)
    assert done["general_stats"]["unreachable"] == 1
    assert done["general_stats"]["unreachable_names"] == [str(b)]
    assert bell["title_key"] == "notif.scanner_done_with_errors"
    assert len(app_sandbox.repo().get_all()) == 2


def test_folder_that_cannot_be_listed_is_reported(client, app_sandbox):
    """資料夾還在、但沒權限列出內容 → 一樣算沒更新到。"""
    a = app_sandbox.folder("a")
    app_sandbox.film(a / "AAA-001.mp4")
    update(client)
    a.chmod(0)
    try:
        done, bell = update(client)
    finally:
        a.chmod(0o755)
    assert done["general_stats"]["unreachable"] == 1
    assert bell["title_key"] == "notif.scanner_done_with_errors"


def test_outer_folder_with_films_only_in_inner_source_is_fine(client, app_sandbox):
    outer = app_sandbox.folder("outer")
    inner = app_sandbox.folder("outer/inner")
    own = app_sandbox.film(outer / "AAA-001.mp4")
    app_sandbox.film(inner / "BBB-001.mp4")
    update(client)
    own.unlink()
    nothing_wrong(*update(client))
