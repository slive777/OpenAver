"""「補齊圖片」只補缺的：自己放的圖、牆上的封面、唯讀來源都不動；沒補成的照實回報。"""
import json
import os

import pytest
from _app_sandbox import color_of, jpeg

from core.database import Video
from core.path_utils import to_file_uri, uri_to_local_fs_path

NFO = "<title>片</title><num>AAA-001</num>"


@pytest.fixture
def lib(client, app_sandbox):
    app_sandbox.write_config(scraper={"external_manager": "jellyfin"}, gallery={"min_size_mb": 0})
    app_sandbox.client = client
    return app_sandbox


def events(app, url):
    return [json.loads(x[6:]) for x in app.client.get(url).text.splitlines() if x.startswith("data: ")]


def update(app):
    assert events(app, "/api/gallery/generate")[-1]["type"] == "done"


def fill(app):
    app.client.get("/api/gallery/jellyfin-check")  # 有 60 秒快取，先查一次才跟畫面上一樣
    done = events(app, "/api/gallery/jellyfin-update")[-1]
    assert done["type"] == "done"
    return done


def files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def crop(app, uri):
    row = app.repo().get_by_path(uri)
    app.client.post("/api/showcase/video/save-focal",
                    json={"path": uri, "focal": "0.2,0.3", "expected_cover_path": row.cover_path})
    assert app.repo().get_by_path(uri).crop_mode == "manual"


def wall(app, uri):
    row = app.repo().get_by_path(uri)
    assert row.cover_path, "封面不見了"
    return color_of(uri_to_local_fs_path(row.cover_path, {})), row.crop_mode


@pytest.mark.parametrize("slot", ["poster", "fanart"])
@pytest.mark.parametrize("ext", [".jpg", ".jpeg", ".png", ".webp"])
def test_own_images_are_not_replaced(lib, slot, ext):
    folders = []
    for name in ("AAA-001", "BBB-002"):  # 一次多部，每部自己放的都要留著
        folder = lib.folder(name)
        lib.film(folder / f"{name}.mp4", cover=jpeg("red"))
        (folder / f"{name}-{slot}{ext}").write_bytes(jpeg("blue", (600, 900)))
        folders.append((name, folder))
    update(lib)
    before = [files(folder) for _, folder in folders]
    assert fill(lib)["updated"] == 2
    other = "fanart" if slot == "poster" else "poster"
    for (name, folder), old in zip(folders, before):
        after = files(folder)
        assert {n: after.get(n) for n in old} == old
        assert set(after) - set(old) == {f"{name}-{other}.jpg"}


@pytest.mark.parametrize("cover, thumb", [
    ("AAA-001-poster.jpg", None),
    ("aaa001pl.jpg", None),      # 夾裡唯一的圖
    ("folder.jpg", None),
    ("pics/c.jpg", "pics/c.jpg"),
    ("zz.jpg", "zz.jpg"),
])
def test_wall_cover_stays_the_same(lib, cover, thumb):
    folder = lib.folder("a")
    video = lib.film(folder / "AAA-001.mp4", nfo=NFO + (f"<thumb>{thumb}</thumb>" if thumb else ""))
    (folder / cover).parent.mkdir(exist_ok=True)
    (folder / cover).write_bytes(jpeg("red"))
    if thumb:
        (folder / "aa.jpg").write_bytes(jpeg("blue"))  # 旁邊另有一張別的圖
    update(lib)
    uri = to_file_uri(str(video))
    crop(lib, uri)
    assert fill(lib)["updated"] == 1
    assert wall(lib, uri) == ("red", "manual")
    assert lib.client.post("/api/showcase/video/refresh", json={"path": uri}).json()["success"]
    assert wall(lib, uri) == ("red", "manual")
    update(lib)
    assert wall(lib, uri) == ("red", "manual")
    assert lib.client.get("/api/gallery/jellyfin-check").json()["data"]["need_update"] == 0


def test_two_cards_sharing_one_poster_both_keep_crop(lib):
    folder = lib.folder("a")
    uris = [to_file_uri(str(lib.film(folder / f"AAA-001.{ext}", nfo=NFO))) for ext in ("mp4", "mkv")]
    (folder / "AAA-001-poster.jpg").write_bytes(jpeg("red", (600, 900)))
    update(lib)
    for uri in uris:
        crop(lib, uri)
    assert fill(lib)["updated"] == 2
    for uri in uris:
        assert lib.client.post("/api/showcase/video/refresh", json={"path": uri}).json()["success"]
        assert wall(lib, uri) == ("red", "manual")
    update(lib)
    for uri in uris:
        assert wall(lib, uri) == ("red", "manual")


def test_readonly_film_keeps_crop_after_fill_and_reread(lib):
    """唯讀片的封面是輸出夾的 -poster：補齊後再「重新讀取」，裁切還在。"""
    folder = lib.folder("a", readonly=True, output_path=str(lib.media / "out"))
    video = lib.film(folder / "SONE-205.mp4", nfo="<title>片</title><num>SONE-205</num>", cover=jpeg("red"))
    update(lib)
    uri = to_file_uri(str(video))
    cover = uri_to_local_fs_path(lib.repo().get_by_path(uri).cover_path, {})
    stem = cover.removesuffix("-fanart.jpg")
    assert stem != cover
    os.remove(cover)
    video.with_suffix(".jpg").unlink()  # 來源旁沒有圖，牆上只剩輸出夾的海報
    with open(stem + "-poster.jpg", "wb") as f:
        f.write(jpeg("red", (600, 900)))
    assert lib.client.post("/api/showcase/video/refresh", json={"path": uri}).json()["success"]
    crop(lib, uri)

    assert fill(lib)["updated"] == 1
    assert lib.client.post("/api/showcase/video/refresh", json={"path": uri}).json()["success"]

    assert wall(lib, uri) == ("red", "manual")


@pytest.mark.parametrize("with_output", [True, False])
def test_never_writes_into_readonly_source(lib, with_output):
    extra = {"output_path": str(lib.media / "out")} if with_output else {}
    folder = lib.folder("a", readonly=True, **extra)
    video = lib.film(folder / "SONE-205.mp4", cover=jpeg("red"))
    lib.repo().upsert(Video(path=to_file_uri(str(video)), number="SONE-205", title="x",
                            cover_path=to_file_uri(str(video.with_suffix(".jpg")))))
    before = files(folder)
    assert lib.client.get("/api/gallery/jellyfin-check").json()["data"]["need_update"] == 0
    fill(lib)
    assert files(folder) == before


def test_failures_are_counted_and_the_rest_still_filled(lib):
    folder = lib.folder("a")
    long_name = "L" * 248  # 影片和封面放得下，加上 -poster／-fanart 就超過 255
    lib.film(folder / "long" / f"{long_name}.mp4", cover=jpeg("red"))
    lib.film(folder / "bad" / "BAD-001.mp4", cover=b"not an image")
    lib.film(folder / "ok" / "AAA-001.mp4", cover=jpeg("red"))
    update(lib)
    done = fill(lib)
    assert (done["updated"], done["failed"], done["too_long"]) == (1, 2, 1)
    assert os.path.isfile(folder / "ok" / "AAA-001-poster.jpg")
    assert "已補齊 1 部" in done["message"]


def test_half_written_image_does_not_count_as_done(lib, monkeypatch):
    """寫到一半磁碟滿 → 不留半張圖；空間有了再按一次就補得起來。"""
    folder = lib.folder("a")
    lib.film(folder / "AAA-001.mp4", cover=jpeg("red"))
    update(lib)
    before = files(folder)

    def disk_full(_src, dst, *_a, **_k):
        with open(dst, "wb") as f:
            f.write(b"half")
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr("shutil.copy2", disk_full)
        m.setattr("PIL.Image.Image.save", disk_full)
        assert fill(lib)["failed"] == 1
    assert files(folder) == before
    assert fill(lib)["updated"] == 1
    assert color_of(folder / "AAA-001-fanart.jpg") == "red"
