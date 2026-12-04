"""tests/integration/test_showcase_url_encoding.py — TASK-213b-T2：片庫清單網址編碼變體。

`?for=web`：封面／縮圖／劇照網址裡的非 ASCII 原樣保留、ASCII 照舊全跳脫，
瀏覽器（TestClient/httpx 依同規則編碼）請求該網址拿回 200 與正確位元組；
不帶參數：今天的全編碼寫法逐位元組不變；兩變體 ETag 不同、各自 304。
"""
from __future__ import annotations

import pytest
from urllib.parse import quote

from PIL import Image

from core.database import Video, VideoRepository, init_db
from core.path_utils import to_file_uri, uri_to_local_fs_path


def _make_jpg(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), (120, 60, 200)).save(path, "JPEG")
    return path


@pytest.fixture
def enc_setup(tmp_path, mocker):
    """資料夾／封面／劇照檔名含中文＋空白＋#＋&＋% 的單部片；真 JPG 供實際請求。"""
    video_dir = tmp_path / "影片 資料夾#1&2%3"
    video_dir.mkdir()
    mp4 = video_dir / "測試 影片#1&2%3.mp4"
    mp4.write_bytes(b"fake-video-bytes")
    cover = video_dir / "封面 圖#1&2%3.jpg"
    _make_jpg(cover)
    fan = video_dir / "劇照 圖#1&2%3.jpg"
    _make_jpg(fan)

    video_uri = to_file_uri(str(mp4), {})
    cover_uri = to_file_uri(str(cover), {})
    fan_uri = to_file_uri(str(fan), {})
    db_path = tmp_path / "enc.db"
    init_db(db_path)
    VideoRepository(db_path).upsert_batch([Video(
        path=video_uri, number="ENC-001", title="T",
        cover_path=cover_uri, sample_images=[fan_uri],
    )])
    thumb_dir = tmp_path / "thumb"
    thumb_dir.mkdir()
    mocker.patch("core.thumbnail_cache._thumb_dir", return_value=thumb_dir)

    base_config = {
        "gallery": {"directories": [str(tmp_path)], "path_mappings": {}},
        "thumbnail_cache_enabled": False,
    }
    return {
        "db_path": db_path, "video_uri": video_uri, "cover_uri": cover_uri,
        "fan_uri": fan_uri, "cover_fs": str(cover), "fan_fs": str(fan),
        "base_config": base_config,
    }


def _wire(mocker, setup, enabled):
    config = dict(setup["base_config"])
    config["thumbnail_cache_enabled"] = enabled
    mocker.patch("web.routers.showcase.get_db_path", return_value=setup["db_path"])
    mocker.patch("web.routers.showcase.load_config", return_value=config)
    mocker.patch("web.routers.gallery_media.get_db_path", return_value=setup["db_path"])
    mocker.patch("web.routers.gallery_media.load_config", return_value=config)
    return config


def _one_video(client, params=None):
    resp = client.get("/api/showcase/videos", params=params or {})
    assert resp.status_code == 200
    videos = resp.json()["videos"]
    assert len(videos) == 1
    return videos[0]


@pytest.mark.parametrize("enabled", [True, False])
def test_for_web_urls_resolve_to_same_file(client, enc_setup, mocker, enabled):
    """`?for=web`：中文原樣、`#&%`空白仍編碼；該網址請求回 200 且位元組＝原檔。"""
    _wire(mocker, enc_setup, enabled)
    v = _one_video(client, params={"for": "web"})
    for url in [v["cover_full_url"], *v["sample_images"]]:
        assert "影片" in url
        for enc in ("%23", "%26", "%25", "%20"):
            assert enc in url
    assert "封面" in v["cover_full_url"]
    assert "劇照" in v["sample_images"][0]
    if enabled:
        assert "測試" in v["cover_url"] and "影片" in v["cover_url"]

    img = client.get(v["cover_full_url"])
    assert img.status_code == 200
    assert img.content == open(enc_setup["cover_fs"], "rb").read()
    fan = client.get(v["sample_images"][0])
    assert fan.status_code == 200
    assert fan.content == open(enc_setup["fan_fs"], "rb").read()
    thumb = client.get(v["cover_url"])
    assert thumb.status_code == 200


@pytest.mark.parametrize("enabled", [True, False])
def test_default_variant_urls_unchanged(client, enc_setup, mocker, enabled):
    """不帶參數：全編碼寫法、不含原樣中文；該網址請求回 200 且位元組＝原檔。"""
    _wire(mocker, enc_setup, enabled)
    v = _one_video(client)
    cover_fs = uri_to_local_fs_path(enc_setup["cover_uri"], {})
    assert v["cover_full_url"] == f"/api/gallery/image?path={quote(cover_fs, safe='')}"
    for url in [v["cover_url"], v["cover_full_url"], *v["sample_images"]]:
        assert "影片" not in url and "測試" not in url

    img = client.get(v["cover_full_url"])
    assert img.status_code == 200
    assert img.content == open(enc_setup["cover_fs"], "rb").read()
    thumb = client.get(v["cover_url"])
    assert thumb.status_code == 200


def test_variants_etag_differ_and_each_304s(client, enc_setup, mocker):
    """兩變體 ETag 不同；各自帶自己的 ETag 再要一次＝304；交叉帶則不是 304。"""
    _wire(mocker, enc_setup, False)
    default = client.get("/api/showcase/videos")
    web = client.get("/api/showcase/videos", params={"for": "web"})
    etag_default = default.headers["etag"]
    etag_web = web.headers["etag"]
    assert etag_default != etag_web

    headers = {"If-None-Match": etag_default}
    assert client.get("/api/showcase/videos", headers=headers).status_code == 304
    headers = {"If-None-Match": etag_web}
    assert client.get("/api/showcase/videos", params={"for": "web"}, headers=headers).status_code == 304

    headers = {"If-None-Match": etag_web}
    assert client.get("/api/showcase/videos", headers=headers).status_code == 200
    headers = {"If-None-Match": etag_default}
    r = client.get("/api/showcase/videos", params={"for": "web"}, headers=headers)
    assert r.status_code == 200
