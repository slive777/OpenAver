"""TASK-209a-T1：POST /user-rating 四態＋404＋422＋回應 user_rating。"""
import pytest
from fastapi.testclient import TestClient
from urllib.parse import quote

from core.database import Actress, ActressRepository, init_db


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "actress_rating.db"
    init_db(path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: path)
    return path


@pytest.fixture
def client(db_path, monkeypatch):
    monkeypatch.setattr("web.routers.actress.init_db", lambda: None)
    monkeypatch.setattr("web.routers.actress.get_local_photo_path", lambda name: None)
    from web.app import app
    return TestClient(app)


def _save(db_path, name):
    ActressRepository(db_path).save(Actress(name=name))


def test_user_rating_four_tiers_and_slash(client, db_path):
    _save(db_path, "星女優")
    for tier, value in [("gold", 3), ("silver", 2), ("bronze", 1), ("none", 0)]:
        r = client.post("/api/actresses/user-rating", json={"name": "星女優", "tier": tier})
        assert r.status_code == 200
        assert r.json() == {"success": True, "name": "星女優", "picked": value > 0, "tier": tier, "user_rating": value}
    assert ActressRepository(db_path).get_by_name("星女優").user_rating == 0
    _save(db_path, "A/B")
    r = client.post("/api/actresses/user-rating", json={"name": "A/B", "tier": "silver"})
    assert r.status_code == 200
    assert r.json()["user_rating"] == 2
    assert ActressRepository(db_path).get_by_name("A/B").user_rating == 2


def test_user_rating_missing_actress_404(client, db_path):
    r = client.post("/api/actresses/user-rating", json={"name": "不存在", "tier": "gold"})
    assert r.status_code == 404
    assert r.json() == {"error": "not_found"}
    assert ActressRepository(db_path).get_by_name("不存在") is None


def test_user_rating_bad_tier_422(client, db_path):
    _save(db_path, "星女優")
    r = client.post("/api/actresses/user-rating", json={"name": "星女優", "tier": "diamond"})
    assert r.status_code == 422
    r = client.post("/api/actresses/user-rating", json={"name": "星女優"})
    assert r.status_code == 422


def test_submit_rejects_user_rating_400_and_keeps_value(client, db_path):
    _save(db_path, "審女優")
    ActressRepository(db_path).set_user_rating("審女優", 3)
    r = client.post(f"/api/actresses/{quote('審女優')}", json={"user_rating": 0})
    assert r.status_code == 400
    assert ActressRepository(db_path).get_by_name("審女優").user_rating == 3


def test_list_and_get_include_user_rating(client, db_path):
    _save(db_path, "榜女優")
    ActressRepository(db_path).set_user_rating("榜女優", 3)
    data = client.get("/api/actresses").json()
    item = next(a for a in data["actresses"] if a["name"] == "榜女優")
    assert item["user_rating"] == 3
    assert item["is_favorite"] is True
    one = client.get(f"/api/actresses/{quote('榜女優')}").json()
    assert one["actress"]["user_rating"] == 3
    assert one["is_favorite"] is True
