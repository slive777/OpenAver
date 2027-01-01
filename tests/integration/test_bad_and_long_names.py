"""亂碼檔名、長檔名遇上「更新片庫」與「選資料夾」。

從 HTTP 端點進去，用真檔案、真資料庫（`app_sandbox`），不換掉產品零件。
"""
import json
import os
from pathlib import Path

import pytest
from _app_sandbox import color_of, jpeg

from core.path_utils import to_file_uri, uri_to_fs_path

BIG5 = "中文片名".encode("big5")
SJIS = "日本語".encode("shift_jis")


def put_raw(folder, raw, data=b"v" * 10):
    """放一個檔名是任意位元組的檔（`app_sandbox.film` 只走得了正常檔名）。"""
    with open(os.fsencode(str(folder)) + b"/" + raw, "wb") as f:
        f.write(data)


def mkdir_raw(folder, raw) -> bytes:
    os.mkdir(os.fsencode(str(folder)) + b"/" + raw)
    return os.fsencode(str(folder)) + b"/" + raw


def update(client):
    *_, last, _ = client.get("/api/gallery/generate").text.split("\n\n")
    return json.loads(last.removeprefix("data: "))


def cards(app):
    return {Path(v.path).name: v for v in app.repo().get_all()}


def bell(client):
    return client.get("/api/notifications").json()["items"][0]["title_key"]


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_one_bad_name_does_not_stop_the_update(client, app_sandbox, readonly):
    """亂碼的影片、資料夾、圖、劇照 → 只跳過它們；好片照進、刪掉的照消失、手打標籤留著。"""
    app_sandbox.sources()
    app_sandbox.write_config(scraper={"video_extensions": [".mp4"]})
    b = app_sandbox.folder("b", readonly=readonly)
    c = app_sandbox.folder("c")
    kept = app_sandbox.film(b / "BBB-001.mp4", nfo="<title>好片</title><num>BBB-001</num>")
    gone = app_sandbox.film(b / "GON-001.mp4", nfo="<title>刪掉</title><num>GON-001</num>")
    update(client)
    assert app_sandbox.repo().update_user_tags(to_file_uri(str(kept)), ["珍藏"])

    gone.unlink()
    # 這兩部是新片，這次才會被掃
    app_sandbox.film(c / "CCC-001.mp4")
    put_raw(c, SJIS + b".jpg", jpeg("red"))  # 單片資料夾裡唯一的圖是亂碼
    app_sandbox.film(b / "mixed/MIX-001.mp4")
    put_raw(b / "mixed", BIG5 + b" DDD-001.mp4")
    put_raw(b / "mixed", b"other.jpg", jpeg("green"))
    sub = mkdir_raw(b, SJIS)
    with open(sub + b"/EEE-001.mp4", "wb") as f:
        f.write(b"v" * 10)
    put_raw(b, BIG5 + b".wmv")  # 沒啟用的格式
    (b / "extrafanart").mkdir()
    put_raw(b / "extrafanart", BIG5 + b".jpg", jpeg("red"))

    for _ in range(2):
        assert update(client)["type"] == "done"
        assert bell(client) == "notif.scanner_done_with_errors"  # 亂碼檔名要說

    got = cards(app_sandbox)
    assert sorted(got) == ["BBB-001.mp4", "CCC-001.mp4", "MIX-001.mp4"]
    assert got["BBB-001.mp4"].user_tags == ["珍藏"]
    # 資料夾裡還有另一部（亂碼的）影片 → 那張圖不能配給好片
    assert not got["MIX-001.mp4"].cover_path
    assert not got["BBB-001.mp4"].sample_images
    assert (app_sandbox.root / "gallery_output.html").exists()


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_nested_folder_with_only_bad_names_keeps_the_outer_cards(client, app_sandbox, readonly):
    """整棵樹只看得到亂碼影片 → 當作沒看到影片，不刪卡。"""
    app_sandbox.sources()
    outer = app_sandbox.folder("outer", readonly=readonly)
    inner = app_sandbox.folder("outer/inner")
    film = app_sandbox.film(outer / "AAA-001.mp4", nfo="<title>外層</title><num>AAA-001</num>")
    update(client)

    film.unlink()
    put_raw(inner, BIG5 + b".mp4")
    sub = mkdir_raw(inner, SJIS)
    with open(sub + b"/EEE-001.mp4", "wb") as f:
        f.write(b"v" * 10)

    assert update(client)["type"] == "done"
    assert sorted(cards(app_sandbox)) == ["AAA-001.mp4"]


@pytest.mark.parametrize("readonly", [False, True], ids=["normal", "readonly"])
def test_long_name_gets_in(client, app_sandbox, readonly):
    """80 個日文字的檔名：`.mp4`／`.nfo`／同名封面放得下，`-poster`／`-fanart` 放不下。"""
    app_sandbox.sources()
    a = app_sandbox.folder("a", readonly=readonly)
    bare = app_sandbox.film(a / ("ABC-123 " + "あ" * 80 + ".mp4"))
    full = app_sandbox.film(
        a / ("DEF-456 " + "あ" * 80 + ".mp4"), nfo="<title>長片</title><num>DEF-456</num>", cover=jpeg("red"),
    )

    update(client)

    assert bell(client) == "notif.scanner_done"
    got = cards(app_sandbox)
    assert sorted(got) == sorted([bare.name, full.name])
    assert got[full.name].title == "長片"
    assert color_of(uri_to_fs_path(got[full.name].cover_path)) == "red"


def test_folder_picker_opens_a_level_with_bad_names(client, app_sandbox):
    """「選資料夾」點進有亂碼項目的那層要打得開，清單裡沒有亂碼項目。"""
    a = app_sandbox.folder("a")
    (a / "good").mkdir()
    app_sandbox.film(a / "AAA-001.mp4")
    mkdir_raw(a, BIG5)
    put_raw(a, SJIS + b".mp4")

    for params in ({"path": str(a)}, {"path": str(a), "expand": "videos"}):
        response = client.get("/api/gallery/browse-dir", params=params)
        assert response.status_code == 200
        assert [e["name"] for e in response.json()["entries"]] == ["good"]
    assert [Path(p).name for p in response.json()["files"]] == ["AAA-001.mp4"]
