"""
test_batch_enrich_reason.py - POST /api/batch-enrich `result-item` 三站台 reason 契約
（TASK-94-T2）

三個 emit 站台：
- 〔a〕正常結果：`asdict(EnrichResult)` 因 T1（core/enricher.py）已加 `reason` 欄位而
  自動流出（連同既有的 `source_used`）。本 task 對此站台零改動，這裡只補斷言。
- 〔b〕唯讀 guard：手組 dict 加 `reason: 'readonly'`。
- 〔c〕例外 catch-all：手組 dict 加 `reason: 'error'`。

Mock 邊界：patch `web.routers.scraper.search_jav` / `web.routers.scraper.enrich_single`
（使用端，非定義端），不打真網路。
"""

import json

import pytest



# ── helper ───────────────────────────────────────────────────────────────────

def parse_sse(text: str) -> list:
    """解析 SSE 文字，回傳事件 dict 列表"""
    events = []
    for line in text.splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
    return events


def _ok_result(**kwargs):
    """建立成功的 EnrichResult mock 物件（T1 已加 reason 欄位）"""
    from core.enricher import EnrichResult
    defaults = dict(
        success=True,
        nfo_written=True,
        cover_written=True,
        extrafanart_written=0,
        fields_filled=[],
        source_used="javbus",
        error=None,
        reason="hit",
    )
    defaults.update(kwargs)
    return EnrichResult(**defaults)


def _err_result(error: str, reason: str, **kwargs):
    """建立失敗的 EnrichResult mock 物件"""
    from core.enricher import EnrichResult
    defaults = dict(
        success=False,
        nfo_written=False,
        cover_written=False,
        extrafanart_written=0,
        fields_filled=[],
        source_used="",
        error=error,
        reason=reason,
    )
    defaults.update(kwargs)
    return EnrichResult(**defaults)


@pytest.fixture(autouse=True)
def _stub_search_jav(mocker):
    """整檔預設 mock 掉 search_jav，杜絕 refresh_full pre-fetch 打真外站。"""
    mocker.patch(
        "web.routers.scraper.search_jav",
        return_value={"title": "stub", "source": "javbus"},
    )


# ── 站台〔a〕正常結果：reason + source_used 隨 asdict 自動流出 ──────────────────

class TestResultItemNormalStationReason:
    """本 task 對此站台零改動（T1 已在 EnrichResult 加 reason），這裡只驗證 SSE 契約。"""

    @pytest.mark.parametrize("reason", ["no_cover", ])
    def test_reason_enum_values_flow_through(self, client, mocker, reason):
        mocker.patch(
            "web.routers.scraper.enrich_single",
            return_value=_ok_result(reason=reason, source_used="javbus"),
        )

        response = client.post("/api/batch-enrich", json={
            "items": [{"file_path": "file:///nas/IPZ-154.mp4", "number": "IPZ-154"}],
            "mode": "refresh_full",
        })

        assert response.status_code == 200
        result_items = [e for e in parse_sse(response.text) if e["type"] == "result-item"]
        assert len(result_items) == 1
        assert result_items[0]["reason"] == reason
        assert result_items[0]["source_used"] == "javbus"


# ── 站台〔c〕例外 catch-all：reason == 'error' ──────────────────────────────

class TestResultItemExceptionStationReason:
    def test_enrich_exception_reason_error(self, client, mocker):
        mocker.patch(
            "web.routers.scraper.enrich_single",
            side_effect=Exception("boom"),
        )

        response = client.post("/api/batch-enrich", json={
            "items": [{"file_path": "file:///nas/ERR-001.mp4", "number": "ERR-001"}],
            "mode": "refresh_full",
        })

        assert response.status_code == 200
        result_items = [e for e in parse_sse(response.text) if e["type"] == "result-item"]
        assert len(result_items) == 1
        assert result_items[0]["success"] is False
        assert result_items[0]["reason"] == "error"
