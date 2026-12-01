import os
from pathlib import Path

import pytest
from PIL import Image

from core import actress_photo, thumbnail_cache


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(thumbnail_cache, "_thumb_dir", lambda: tmp_path / "thumb")
    monkeypatch.setattr(actress_photo, "GFRIENDS_DIR", tmp_path / "gf")
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: tmp_path / "test.db")
    monkeypatch.setattr("web.routers.actress.load_config", lambda: {})


def test_thumb_orientation_size_cache_and_invalidation(tmp_path):
    photo = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("RGB", (600, 300), "red").save(photo, exif=exif)
    thumb = thumbnail_cache.get_or_create_actress_thumb("A", photo, "1-2")
    assert thumb == thumbnail_cache.actress_thumb_file_for("A", "1-2")
    with Image.open(thumb) as img:
        assert img.size == (300, 600)
    assert thumbnail_cache.get_or_create_actress_thumb("A", photo, "1-2") == thumb
    other = thumbnail_cache.get_or_create_actress_thumb("A", photo, "2-2")
    assert other.exists() and not thumb.exists()
    thumbnail_cache.invalidate_actress("A")
    assert not other.exists()
    thumbnail_cache.invalidate_actress("missing")


def test_thumb_resize_failure_and_clear(tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (800, 400)).save(photo)
    thumb = thumbnail_cache.get_or_create_actress_thumb("A", photo, "1-1")
    with Image.open(thumb) as img:
        assert img.size == (400, 200)
    assert thumbnail_cache.get_or_create_actress_thumb("B", tmp_path / "missing", "1-1") is None
    thumbnail_cache.clear_all()
    assert not thumb.exists()


def test_scan_local_photos(tmp_path):
    gf = actress_photo.GFRIENDS_DIR
    assert actress_photo.scan_local_photos() == {}
    gf.mkdir()
    for name in ("A.B.jpg", "X.JPG", "X.txt", "Y.jpg", "Y.png"):
        (gf / name).write_bytes(b"x")
    os.utime(gf / "Y.jpg", ns=(1_000_000_000,) * 2)
    os.utime(gf / "Y.png", ns=(2_000_000_000,) * 2)
    (gf / "broken.jpg").symlink_to(gf / "missing")
    photos = actress_photo.scan_local_photos()
    assert set(photos) == {"A.B", "X", "Y"}
    assert photos["Y"][0] == actress_photo.get_local_photo_path("Y") == gf / "Y.png"
    assert all(isinstance(item[0], Path) for item in photos.values())
