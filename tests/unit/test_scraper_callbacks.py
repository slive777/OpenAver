"""
test_scraper_callbacks.py - result_callback 參數行為單元測試

測試範圍：
- result_callback slot index 正確性
- seed event 時機（found:N 後送出）
- 空 target_ids 守衛（不呼叫 result_callback(-1, [])）
- 向後相容性（result_callback=None 不改變行為）
"""

import time

import pytest

from core.scrapers.dmm import DMMScraper, ListResult
from core.scrapers.javbus import JavBusScraper
from core.scrapers.models import Video

pytestmark = pytest.mark.usefixtures("no_entity_lookup", "no_dmm_facts")


@pytest.fixture(autouse=True)
def _no_request_delay(monkeypatch):
    """節流秒數沒有驗證對象，不歸零只是白等。"""
    monkeypatch.setattr(time, "sleep", lambda s: None)


# ============ Helpers ============

def _listing(monkeypatch, *pages):
    """JavBus 清單：第 N 頁回 pages[N-1] 的番號（已解析好的結果），之後都是空頁。"""
    monkeypatch.setattr(
        JavBusScraper, "get_ids_from_search",
        lambda self, keyword, page=1, search_type=0, uncensored=False: pages[page - 1] if page <= len(pages) else [])


def _details(app_sandbox, dates=None):
    """只開 JavBus：每個番號都查得到詳情。"""
    app_sandbox.sources(javbus=lambda n: Video(number=n, title=f"Title {n}", date=(dates or {}).get(n, ""),
                                               source="javbus"))


# ============ search_prefix result_callback 測試 ============

class TestSearchPrefixResultCallback:
    """測試 search_prefix() 的 result_callback 行為"""


    def test_slot_index_matches_target_ids_order(self, app_sandbox, monkeypatch):
        """result-item slot index 必須對應 target_ids 的原始 index"""
        from core.scraper import search_prefix

        ids = ['SONE-100', 'SONE-101', 'SONE-102']
        _listing(monkeypatch, ids)
        _details(app_sandbox)
        callback_calls = []

        search_prefix('SONE', limit=20, result_callback=lambda slot, data: callback_calls.append((slot, data)))

        item_calls = [(s, d) for s, d in callback_calls if s >= 0]
        assert len(item_calls) == 3, f"Expected 3 item calls, got {len(item_calls)}"
        for slot, data in item_calls:
            assert data['number'] == ids[slot], f"Slot {slot} should be {ids[slot]}, got {data['number']}"


    def test_search_prefix_cross_page_boundary(self, app_sandbox, monkeypatch):
        """offset=20 + limit=20 需要跨頁抓取，不能只拿 10 筆"""
        from core.scraper import search_prefix
        from core.search_providers import cursor as cursor_codec

        # offset>0 ⇒ 載入更多必須帶有效 token（175d）
        token = cursor_codec.encode(cursor_codec.Token('javbus', 'keyword'))
        _listing(monkeypatch, [f'SONE-{i:03d}' for i in range(1, 31)], [f'SONE-{i:03d}' for i in range(31, 61)])
        _details(app_sandbox)

        results = search_prefix('SONE', limit=20, offset=20, cursor=token)

        # offset=20 意味著跳過前 20 筆，應該拿到 SONE-021 ~ SONE-040
        assert sorted(r['number'] for r in results) == [f'SONE-{i:03d}' for i in range(21, 41)]

    def test_search_prefix_results_sorted_by_date(self, app_sandbox, monkeypatch):
        """同步 API 回傳結果應按日期排序"""
        from core.scraper import search_prefix

        _listing(monkeypatch, ['SONE-100', 'SONE-101', 'SONE-102'])
        _details(app_sandbox, dates={'SONE-100': '2025-01-01', 'SONE-101': '2025-03-01', 'SONE-102': '2025-02-01'})

        dates = [r['date'] for r in search_prefix('SONE', limit=20)]
        assert dates == ['2025-03-01', '2025-02-01', '2025-01-01']


# ============ search_actress result_callback 測試 ============

class TestSearchActressResultCallback:
    """測試 search_actress() 的 result_callback 行為"""


    def test_fallback_source_gets_none_after_seed_sent(self, app_sandbox, monkeypatch):
        """JavBus 已送出 seed、詳情全失敗 → DMM 拿到 None，不再送第二組骨架卡（R28，I-S3）"""
        from core.scraper import search_actress

        app_sandbox.sources(javbus=None, dmm=None)
        _listing(monkeypatch, ['SONE-001', 'SONE-002'])
        dmm_asked = []
        monkeypatch.setattr(DMMScraper, 'list_contents', lambda self, *a, **kw: (
            dmm_asked.append(1), ListResult([{'id': 'sone00100', 'title': 'T'}], None, False))[1])
        callback_calls = []

        results = search_actress('三上悠亜', limit=20, result_callback=lambda s, d: callback_calls.append((s, d)))

        assert len(dmm_asked) == 1
        assert len(results) == 1
        assert callback_calls == [(-1, ['SONE-001', 'SONE-002'])]  # 只有 JavBus 的 seed，DMM 沒送任何事件


# ============ smart_search result_callback 透傳測試 ============


# ============ discovery_only 參數測試 ============

class TestDiscoveryOnly:
    """測試 discovery_only=True 讓各子函數跳過 Step 2 enrichment"""

    def test_search_prefix_discovery_only_returns_ids_no_enrich(self, app_sandbox, monkeypatch):
        """discovery_only=True: search_prefix 只列番號，不查任何詳情"""
        from core.scraper import search_prefix

        _listing(monkeypatch, ['SONE-100', 'SONE-101', 'SONE-102'])
        _details(app_sandbox)

        results = search_prefix('SONE', limit=20, discovery_only=True)

        assert app_sandbox.asked == []
        assert len(results) == 3
        for r in results:
            assert 'number' in r
            assert r.get('title', '') == ''  # title is empty in discovery mode


# ============ Disabled source absent from auto-search routing (EC-6) ============

class TestDisabledSourceRouting:
    """停用 / 不在 Active Row 的來源不出現在自動搜尋 fan-out 序列；全關仍不 crash（EC-8）。"""

    def test_disabled_source_absent_from_auto_fanout(self, app_sandbox):
        """auto fan-out 只問設定頁開著的來源 — 停用來源不被搜尋"""
        from core.scraper import search_jav

        app_sandbox.sources(jav321=None, javdb=None)  # 只啟用 jav321 + javdb

        assert search_jav('SONE-100', source='auto') is None
        assert [source for source, _ in app_sandbox.asked] == ['jav321', 'javdb']
