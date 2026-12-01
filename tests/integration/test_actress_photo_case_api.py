from fastapi.testclient import TestClient
from PIL import Image

from core.database import Actress, ActressRepository, init_db
from web.app import app


def test_list_photo_url_present_for_case_variant_file_when_fs_case_insensitive(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    gf = tmp_path / "gf"
    gf.mkdir()
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: db)
    monkeypatch.setattr("core.thumbnail_cache._thumb_dir", lambda: tmp_path / "thumb")
    monkeypatch.setattr("core.actress_photo.GFRIENDS_DIR", gf)
    monkeypatch.setattr("web.routers.actress.GFRIENDS_DIR", gf)
    monkeypatch.setattr("web.routers.actress.load_config", lambda: {})
    monkeypatch.setattr("web.routers.actress.actress_faces.kick", lambda: None)
    monkeypatch.setattr("core.actress_photo._glob_case_insensitive", lambda: True)
    init_db(db)
    ActressRepository(db).save(Actress(name="Alice"))
    Image.new("RGB", (20, 20)).save(gf / "ALICE.jpg")
    response = TestClient(app).get("/api/actresses")
    assert response.status_code == 200
    item = next(item for item in response.json()["actresses"] if item["name"] == "Alice")
    assert item["photo_url"] is not None
