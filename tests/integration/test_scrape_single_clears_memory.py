"""scrape-single 成功時清除失敗記憶（TASK-144-T6，DoD 8-9）。"""
import pytest

from core.database import organize_failures


@pytest.mark.parametrize("clear_breaks", [False, True])
def test_successful_organize_clears_not_found_memory(client, app_sandbox, tmp_path, monkeypatch, clear_breaks):
    """番號記成 not_found 後手動整理成功 → 記憶消失；清記憶本身出錯也不影響整理結果（不變成 500）。"""
    organize_failures.record_failure("not_found", "CAWD-500", "CAWD-500")
    assert organize_failures.should_skip("not_found", "CAWD-500") is True
    if clear_breaks:
        def exploding_clear(*_a, **_kw):
            raise RuntimeError("Database connection suddenly dropped")

        monkeypatch.setattr("core.database.organize_failures.clear_on_success", exploding_clear)

    resp = client.post("/api/scrape-single", json={
        "file_path": str(app_sandbox.film(tmp_path / "CAWD-500.mp4")), "number": "CAWD-500",
        "metadata": {"title": "Test Movie"},
    })

    assert resp.status_code == 200 and resp.json()["success"] is True, resp.text
    assert organize_failures.should_skip("not_found", "CAWD-500") is clear_breaks
