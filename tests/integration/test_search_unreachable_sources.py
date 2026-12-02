"""batch-search include_covers 與 unreachable_sources 只在非空時出現。替身為我們自己的 smart_search，不打真站。"""

import pytest

import web.routers.search as search_router


def _card(n):
    return {"number": n, "title": "t", "cover": "http://x/c.jpg", "preview_cover_url": "http://x/p.jpg"}


def test_include_covers_false_strips_cover_fields(client, monkeypatch):
    monkeypatch.setattr(search_router, "smart_search", lambda q, **kw: [_card(q)])
    body = client.post("/api/batch-search", json={"numbers": ["SONE-205"], "include_covers": False}).json()
    entry = body["results"]["SONE-205"]
    assert entry["found"] is True and entry["title"] == "t"
    assert "cover" not in entry and "preview_cover_url" not in entry


def test_include_covers_true_keeps_cover_fields(client, monkeypatch):
    monkeypatch.setattr(search_router, "smart_search", lambda q, **kw: [_card(q)])
    entry = client.post("/api/batch-search", json={"numbers": ["SONE-205"]}).json()["results"]["SONE-205"]
    assert entry["cover"] and entry["preview_cover_url"]


def test_batch_not_found_key_only_when_unreachable(client, monkeypatch):
    def fake(q, meta=None, **kw):
        if q == "DOWN-001":
            meta["unreachable_sources"] = ["javdb"]
        return []

    monkeypatch.setattr(search_router, "smart_search", fake)
    res = client.post("/api/batch-search", json={"numbers": ["DOWN-001", "NONE-001"]}).json()["results"]
    assert res["DOWN-001"] == {"found": False, "unreachable_sources": ["javdb"]}
    assert res["NONE-001"] == {"found": False}


@pytest.mark.parametrize("unreachable", [["javdb", "dmm"], []])
def test_api_search_auto_not_found(client, monkeypatch, unreachable):
    def fake(q, meta=None, **kw):
        if unreachable:
            meta["unreachable_sources"] = list(unreachable)
        return []

    monkeypatch.setattr(search_router, "smart_search", fake)
    monkeypatch.setattr(search_router, "_detect_mode", lambda q, resolve_makers=False: "exact")  # 不碰片庫 DB
    body = client.get("/api/search", params={"q": "SONE-205"}).json()
    assert body["success"] is False
    if unreachable:
        assert body["unreachable_sources"] == unreachable
    else:
        assert "unreachable_sources" not in body
