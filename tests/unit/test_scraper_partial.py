"""
test_scraper_partial.py - search_partial() callback 行為單元測試

測試範圍：
- search_partial() seed callback (-1, candidates) 正確性
- search_partial() result-item callback (idx, data) 正確性
- 向後相容性（result_callback=None 不改變行為）
- slot mapping 確定性（as_completed 順序不影響 idx 對位）
- smart_search() partial 分支透傳 result_callback / status_callback
"""

import time

import pytest

from core.scrapers.models import Video


@pytest.fixture(autouse=True)
def _found(app_sandbox, monkeypatch):
    """只開 JavBus：IPZZ-030～032 查得到，其餘查無。"""
    monkeypatch.setattr(time, "sleep", lambda s: None)
    app_sandbox.sources(javbus=lambda n: Video(number=n, title=f"Title {n}", source="javbus")
                        if n in ("IPZZ-030", "IPZZ-031", "IPZZ-032") else None)


# ============ Helpers ============


# ============ search_partial result_callback tests ============

class TestSearchPartialCallback:
    """Tests for search_partial() callback behaviour."""


    def test_search_partial_no_callback_backward_compat(self):
        """Calling search_partial without callbacks should not raise and should return a list."""
        from core.scraper import search_partial

        results = search_partial('IPZZ-03')

        assert sorted(r['number'] for r in results) == ['IPZZ-030', 'IPZZ-031', 'IPZZ-032']

    def test_search_partial_deterministic_slot_mapping(self):
        """idx in result-item callback must correspond to candidates[idx], regardless of as_completed order."""
        from core.scraper import search_partial

        callback_calls = []

        search_partial('IPZZ-03', result_callback=lambda slot, data: callback_calls.append((slot, data)))

        # Verify seed received the full candidates list
        seeds = [d for s, d in callback_calls if s == -1]
        assert seeds == [[f'IPZZ-03{i}' for i in range(10)]]

        # Verify each (idx, data) maps to the correct candidate
        item_calls = [(s, d) for s, d in callback_calls if s >= 0]
        assert {s for s, _ in item_calls} == {0, 1, 2}
        for idx, data in item_calls:
            assert data['number'] == seeds[0][idx], f"Slot {idx} got {data['number']}"


# ============ smart_search partial passthrough test ============


# ============ status_callback event tests ============

class TestSearchPartialStatusEvents:
    """Tests for status_callback event uniqueness."""

    def test_search_partial_status_callback_events(self):
        """status_callback should emit exactly one ('javbus','searching') and one ('done','found:N')."""
        from core.scraper import search_partial

        status_calls = []

        search_partial('IPZZ-03', status_callback=lambda source, status: status_calls.append((source, status)))

        # First call must be ('javbus', 'searching')
        assert status_calls[0] == ('javbus', 'searching'), \
            f"First status should be ('javbus', 'searching'), got {status_calls[0]}"

        # Last call must be ('done', 'found:N')
        assert status_calls[-1][0] == 'done', \
            f"Last status source should be 'done', got {status_calls[-1][0]}"
        assert status_calls[-1][1].startswith('found:'), \
            f"Last status should start with 'found:', got {status_calls[-1][1]}"

        # Exactly one 'javbus searching'
        searching_calls = [c for c in status_calls if c == ('javbus', 'searching')]
        assert len(searching_calls) == 1, \
            f"Expected exactly 1 ('javbus','searching'), got {len(searching_calls)}"

        # Exactly one 'done' event
        done_calls = [c for c in status_calls if c[0] == 'done']
        assert len(done_calls) == 1, \
            f"Expected exactly 1 ('done',...), got {len(done_calls)}"

