"""
Integration tests for POST /api/scraper/fetch-samples (b5)

spec-48b §b3 — capabilities 揭露（資料夾閘門見 test_api_fetch_samples_folder.py）
"""
from core import access_auth


def test_capabilities_exposes_fetch_samples(client, app_sandbox):
    """GET /api/capabilities → tools 陣列含 fetch_samples，且 confirmation_required=True"""
    access_auth.ensure_schema()
    access_auth.reset_state_for_tests()
    try:
        resp = client.get("/api/capabilities")
    finally:
        access_auth.reset_state_for_tests()
    assert resp.status_code == 200
    tools = {t["name"]: t for t in resp.json().get("tools", [])}
    assert "fetch_samples" in tools, "fetch_samples tool 未在 capabilities 中揭露"
    tool = tools["fetch_samples"]
    assert tool.get("confirmation_required") is True
    assert tool.get("side_effect") is True
    assert tool.get("method") == "POST"
    assert "/api/scraper/fetch-samples" in tool.get("path", "")
