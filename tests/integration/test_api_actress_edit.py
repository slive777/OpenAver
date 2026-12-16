"""手改欄位 API：驗證拒絕不寫入、單欄寫入／清空語意。"""

from dataclasses import asdict

import pytest
from fastapi.testclient import TestClient

from core.database import Actress, ActressRepository, init_db

NAME = "三上悠亜"
FIELDS_URL = f"/api/actresses/{NAME}/fields"
AI_URL = f"/api/actresses/{NAME}"


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "actress_edit.db"
    init_db(path)
    monkeypatch.setattr("core.database.connection.get_db_path", lambda: path)
    return path


@pytest.fixture
def client(db_path):
    from web.app import app
    return TestClient(app)


def _seed(db_path):
    ActressRepository(db_path).save(Actress(
        name=NAME, name_en="Yua Mikami", birth="1993-08-16", height="158cm",
        cup="E", bust=88, waist=58, hip=85, hometown="東京都", hobby="遊戲",
        agency="事務所", debut_work="作品", tags=["美少女"], nickname="暱稱",
        blog_url="https://example.com/blog", official_url="https://example.com",
        photo_source="wiki", primary_text_source="local",
        auto_focal="0.3000,0.4000", crop_mode="manual",
    ))
    return ActressRepository(db_path).get_by_name(NAME)


def _snap(actress):
    data = asdict(actress)
    data.pop("updated_at", None)
    return data


@pytest.mark.parametrize("body,field,reason", [
    ({"height": "999"}, "height", "range"),
    ({"birth": "2025-02-30"}, "birth", "date_invalid"),
    ({"blog_url": "javascript:alert(1)"}, "blog_url", "scheme"),
    ({"agency": "x"}, "agency", "unknown_field"),
    ({"hobby": "x", "height": "999"}, "height", "range"),
])
def test_edit_fields_rejects_invalid_without_writing(client, db_path, body, field, reason):
    before = _snap(_seed(db_path))
    response = client.post(FIELDS_URL, json=body)
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_field", "field": field, "reason": reason}
    assert _snap(ActressRepository(db_path).get_by_name(NAME)) == before

    if field == "blog_url":
        ai = client.post(AI_URL, json={"blog_url": "twitter.com/x"})
        assert ai.status_code == 200
        assert ActressRepository(db_path).get_by_name(NAME).blog_url == "twitter.com/x"

    if field == "height" and "hobby" not in body:
        empty = client.post(FIELDS_URL, json={})
        assert empty.status_code == 400
        assert empty.json() == {"error": "empty"}
        missing = client.post("/api/actresses/不存在的人/fields", json={"hobby": "x"})
        assert missing.status_code == 404
        assert missing.json() == {"error": "not_found"}


def test_edit_fields_writes_only_that_field_and_clear_semantics(client, db_path):
    before = _snap(_seed(db_path))

    changed = client.post(FIELDS_URL, json={"hobby": "攝影"})
    assert changed.status_code == 200
    assert set(changed.json()) == {"success", "actress"}
    assert changed.json()["success"] is True
    assert changed.json()["actress"]["hobby"] == "攝影"
    assert "aliases" in changed.json()["actress"]
    mid = _snap(ActressRepository(db_path).get_by_name(NAME))
    assert mid == {**before, "hobby": "攝影"}
    assert mid["primary_text_source"] == "local"

    assert client.post(FIELDS_URL, json={"hobby": ""}).status_code == 200
    after_hobby = ActressRepository(db_path).get_by_name(NAME)
    assert after_hobby.hobby == ""
    assert _snap(after_hobby) == {**before, "hobby": ""}

    assert client.post(FIELDS_URL, json={"bust": None}).status_code == 200
    after_bust = ActressRepository(db_path).get_by_name(NAME)
    assert after_bust.bust is None
    assert _snap(after_bust) == {**before, "hobby": "", "bust": None}

    assert client.post(FIELDS_URL, json={"blog_url": "https://x.test/a"}).status_code == 200
    final = ActressRepository(db_path).get_by_name(NAME)
    assert final.blog_url == "https://x.test/a"
    assert _snap(final) == {**before, "hobby": "", "bust": None, "blog_url": "https://x.test/a"}
    assert (final.primary_text_source, final.photo_source, final.auto_focal,
            final.crop_mode, final.tags, final.agency) == (
        "local", "wiki", "0.3000,0.4000", "manual", ["美少女"], "事務所")
    got = client.get(AI_URL).json()["actress"]
    assert (got["blog_url"], got["hobby"], got["bust"]) == ("https://x.test/a", "", None)


# ---------------------------------------------------------------------------
# TASK-220-T3a 預算④：併發互斥 + 端到端一格
# ---------------------------------------------------------------------------

def test_concurrent_mutual_alias_add_and_e2e(client, db_path):
    """INV-5：A 加 X、B 加 X 恰一個 200；同名冪等；有卡 X → merge_required。"""
    import threading

    from core.database import AliasRepository

    ActressRepository(db_path).save(Actress(name="CardA"))
    ActressRepository(db_path).save(Actress(name="CardB"))
    ActressRepository(db_path).save(Actress(name="HasCardX"))

    # 端到端：成功 → 舊別名 API 看得到 → 同名冪等 → 有卡 409
    r1 = client.post("/api/actresses/CardA/aliases", json={"alias": "FreeName"})
    assert r1.status_code == 200
    assert any(a["name"] == "FreeName" for a in r1.json()["aliases"])
    legacy = client.get("/api/actress-aliases/CardA")
    assert legacy.status_code == 200
    assert "FreeName" in legacy.json()["group"]["aliases"]
    r2 = client.post("/api/actresses/CardA/aliases", json={"alias": "FreeName"})
    assert r2.status_code == 200
    r3 = client.post("/api/actresses/CardA/aliases", json={"alias": "HasCardX"})
    assert r3.status_code == 409
    assert r3.json()["error"] == "merge_required"

    # 併發互斥：兩卡搶同一新名
    AliasRepository(db_path).delete("CardA")
    results = []

    def _post(card):
        results.append(client.post(f"/api/actresses/{card}/aliases", json={"alias": "RaceX"}))

    t1 = threading.Thread(target=_post, args=("CardA",))
    t2 = threading.Thread(target=_post, args=("CardB",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()
    codes = sorted(r.status_code for r in results)
    assert codes == [200, 409], codes
    groups = AliasRepository(db_path).get_all()
    holders = [g for g in groups if "RaceX" in g.aliases or g.primary_name == "RaceX"]
    assert len(holders) == 1
    assert holders[0].primary_name in {"CardA", "CardB"}
    assert holders[0].aliases.count("RaceX") == 1 or "RaceX" in holders[0].aliases
