"""
Integration tests for POST /api/scraper/fetch-samples (b5)

spec-48b §b3 — multi-video folder gate + fetch_samples_only() integration
"""
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from core.database import Video
from core.path_utils import to_file_uri


@pytest.fixture(scope="module")
def client():
    from web.app import app
    return TestClient(app)


class TestFetchSamplesEndpoint:
    """spec-48b §b3 — POST /api/scraper/fetch-samples

    邊界條件：
    - 單片資料夾 → 呼叫 fetch_samples_only()，回傳 EnrichResult dict
    - 資料夾在影片牆上不只一張卡（有別部片或認不出番號的檔）→ success=False，error=multi_video_folder，不呼叫 fetch_samples_only()
    - 空資料夾（count=0）→ 視為單片，放行
    - 缺少必填欄位 → 422
    - capabilities 揭露 fetch_samples 含 confirmation_required: true
    """


    def test_multi_video_folder_returns_gate_response(self, client):
        """count=3：gate 觸發，不呼叫 fetch_samples_only()，回傳 multi_video_folder 錯誤"""
        with patch("web.routers.scraper.VideoRepository") as mock_repo_cls, \
             patch("web.routers.scraper.fetch_samples_only") as mock_fetch:
            mock_repo = MagicMock()
            mock_repo.get_by_folder_uri_prefix.return_value = [
                Video(path=to_file_uri(f"/home/user/movies/mixed_folder/{n}.mp4"), number=n)
                for n in ("SONE-205", "SSIS-001", "IPX-001")
            ]
            mock_repo_cls.return_value = mock_repo

            resp = client.post("/api/scraper/fetch-samples", json={
                "file_path": to_file_uri("/home/user/movies/mixed_folder/SONE-205.mp4"),
                "number": "SONE-205",
            })

        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is False
        assert data["error"] == "multi_video_folder"
        assert data["count"] == 3
        assert data["extrafanart_written"] == 0
        mock_fetch.assert_not_called()


    def test_capabilities_exposes_fetch_samples(self, client, tmp_path, monkeypatch):
        """GET /api/capabilities → tools 陣列含 fetch_samples，且 confirmation_required=True"""
        # 冷啟動 load_snapshot()（core/access_auth.py）未 mock 前會連上 output/openaver.db。
        # 同手法見 tests/integration/test_capabilities_auth.py 的 auth_db fixture。
        import core.access_auth as access_auth

        db_path = tmp_path / "access.db"
        monkeypatch.setattr("core.access_auth.get_db_path", lambda: db_path)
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
