import os
import threading
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from core import thumbnail_cache
from core.database import Actress, ActressRepository, init_db
from web.app import app


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db)
    monkeypatch.setattr("core.thumbnail_cache._thumb_dir", lambda: tmp_path / "thumb")
    gf = tmp_path / "gf"
    gf.mkdir()
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", gf)
    monkeypatch.setattr("web.routers.actress.GFRIENDS_DIR", gf)
    state = {"thumbnail_cache_enabled": True}
    monkeypatch.setattr("web.routers.actress.load_config", lambda: state)
    monkeypatch.setattr("web.routers.actress.actress_faces.kick", lambda: None)
    init_db(db)
    ActressRepository(db).save(Actress(name="Alice"))
    photo = gf / "Alice.jpg"
    Image.new("RGB", (800, 500), "red").save(photo)
    return TestClient(app), state, photo, tmp_path


def test_thumb_enabled_and_disabled(env):
    client, state, photo, tmp = env
    state["thumbnail_cache_enabled"] = False
    r = client.get("/api/actresses/thumb/Alice")
    assert r.content == photo.read_bytes() and r.headers["cache-control"] == "no-cache"
    original = r.headers["etag"]
    assert client.get("/api/actresses", headers={}).json()["actresses"][0]["photo_thumb_url"] is None
    assert not list((tmp / "thumb").rglob("*"))
    state["thumbnail_cache_enabled"] = True
    r = client.get("/api/actresses/thumb/Alice", headers={"If-None-Match": original})
    assert r.status_code == 200 and r.headers["content-type"] == "image/webp"
    assert Image.open(BytesIO(r.content)).width == 400
    assert r.headers["etag"] != original
    cached = client.get("/api/actresses/thumb/Alice", headers={"If-None-Match": r.headers["etag"]})
    assert cached.status_code == 304 and cached.content == b""
    assert len(list((tmp / "thumb" / "actress").rglob("*.webp"))) == 1
    assert client.get("/api/actresses/thumb/missing").status_code == 404


def test_thumb_failure_recovers_with_original_etag(env, monkeypatch):
    client, _, photo, _ = env
    real = thumbnail_cache.get_or_create_actress_thumb
    monkeypatch.setattr(thumbnail_cache, "get_or_create_actress_thumb", lambda *a, **k: None)
    failed = client.get("/api/actresses/thumb/Alice")
    assert failed.content == photo.read_bytes()
    monkeypatch.setattr(thumbnail_cache, "get_or_create_actress_thumb", real)
    restored = client.get("/api/actresses/thumb/Alice", headers={"If-None-Match": failed.headers["etag"]})
    assert restored.status_code == 200 and restored.headers["content-type"] == "image/webp"
    assert restored.headers["etag"] != failed.headers["etag"]


def test_thumb_not_left_behind_when_switch_turned_off_during_generation(env, monkeypatch):
    client, state, photo, tmp = env
    started, release = threading.Event(), threading.Event()
    real = thumbnail_cache.atomic_write
    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(10)
        args[0].parent.mkdir(parents=True, exist_ok=True)
        return real(*args, **kwargs)
    monkeypatch.setattr(thumbnail_cache, "atomic_write", delayed)
    responses = []
    thread = threading.Thread(target=lambda: responses.append(client.get("/api/actresses/thumb/Alice")))
    thread.start()
    try:
        assert started.wait(10)
        state["thumbnail_cache_enabled"] = False
        thumbnail_cache.clear_all()
    finally:
        release.set()
        thread.join(10)
    assert not thread.is_alive() and responses[0].content == photo.read_bytes()
    assert state["thumbnail_cache_enabled"] is False
    assert not list((tmp / "thumb" / "actress").rglob("*.webp"))


def test_photo_endpoint_etag_changes_when_photo_replaced(env):
    client, _, photo, _ = env
    first = client.get("/api/actresses/photo/Alice")
    assert first.headers["cache-control"] == "no-cache"
    cached = client.get("/api/actresses/photo/Alice", headers={"If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304 and cached.content == b""
    old = photo.stat().st_mtime_ns
    Image.new("RGB", (800, 500), "blue").save(photo)
    os.utime(photo, ns=(old + 10**9,) * 2)
    changed = client.get("/api/actresses/photo/Alice", headers={"If-None-Match": first.headers["etag"]})
    assert changed.status_code == 200 and changed.headers["etag"] != first.headers["etag"]


def test_list_etag_changes_when_switch_photo_dir_or_day_changes(env, monkeypatch):
    client, state, photo, _ = env
    day = ["2026-01-01"]
    monkeypatch.setattr("web.routers.actress._today_str", lambda: day[0])
    first = client.get("/api/actresses")
    etag = first.headers["etag"]
    cached = client.get("/api/actresses", headers={"If-None-Match": etag})
    assert cached.status_code == 304 and cached.content == b""
    state["thumbnail_cache_enabled"] = False
    changed = client.get("/api/actresses", headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    etag = changed.headers["etag"]
    old = photo.stat().st_mtime_ns
    os.utime(photo, ns=(old + 10**9,) * 2)
    changed = client.get("/api/actresses", headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag
    etag = changed.headers["etag"]
    day[0] = "2026-01-02"
    changed = client.get("/api/actresses", headers={"If-None-Match": etag})
    assert changed.status_code == 200 and changed.headers["etag"] != etag


def test_upload_delete_invalidate_and_stamp(env):
    client, _, _, tmp = env
    assert client.get("/api/actresses/thumb/Alice").status_code == 200
    old = list((tmp / "thumb" / "actress").rglob("*.webp"))
    data = BytesIO()
    Image.new("RGB", (300, 500), "blue").save(data, "PNG")
    upload = client.post("/api/actresses/Alice/photo/upload", files={"file": ("photo.png", data.getvalue(), "image/png")})
    assert upload.status_code == 200 and len(upload.json()) == 4
    assert not any(p.exists() for p in old)
    item = client.get("/api/actresses").json()["actresses"][0]
    assert "?v=" not in item["photo_url"]
    assert upload.json()["photo_url"].split("?v=")[1] == item["photo_thumb_url"].split("?v=")[1]
    assert client.get("/api/actresses/thumb/Alice").status_code == 200
    assert client.delete("/api/actresses/Alice").status_code == 200
    assert not list((tmp / "thumb" / "actress").rglob("*.webp"))


def test_list_scans_and_reads_favorites_once(env, monkeypatch):
    import web.routers.actress as router
    client, _, _, _ = env
    scans, reads = [], []
    scan = router.scan_local_photos
    get_all = ActressRepository.get_all
    def counted_scan():
        scans.append(1)
        return scan()
    def counted_get_all(repo):
        reads.append(1)
        return get_all(repo)
    monkeypatch.setattr(router, "scan_local_photos", counted_scan)
    monkeypatch.setattr(ActressRepository, "get_all", counted_get_all)
    response = client.get("/api/actresses")
    assert response.status_code == 200 and len(scans) == len(reads) == 1
    cached = client.get("/api/actresses", headers={"If-None-Match": response.headers["etag"]})
    assert cached.status_code == 304 and len(scans) == 2 and len(reads) == 1
