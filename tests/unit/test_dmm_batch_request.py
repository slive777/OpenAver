"""DMM fetch_details 請求形狀測試（TASK-227a-T1）。"""
import re
from collections import Counter
from unittest.mock import MagicMock, patch

from core.proxy_policy import ProxySettings
from core.scrapers.dmm import DMMScraper
from core.scrapers.models import ScraperConfig


def _make_scraper(monkeypatch):
    import core.scrapers.dmm as dmm_module
    monkeypatch.setattr(dmm_module, "_shipped_table_cache", {})
    config = ScraperConfig(proxy_settings=ProxySettings(url="http://test-proxy:8080"))
    return DMMScraper(config)


def _empty_ok_response():
    resp = MagicMock()
    resp.status_code = 200
    resp.json = lambda: {"data": {}}
    return resp


def test_fetch_details_splits_into_batches_of_50(monkeypatch):
    """120 個 id → 3 個請求，每批 ≤50，120 個 id 恰各送一次。"""
    scraper = _make_scraper(monkeypatch)
    ids = [f"cid{i:05d}" for i in range(120)]
    mock_post = MagicMock(return_value=_empty_ok_response())

    with patch.object(scraper._session, "post", mock_post):
        scraper.fetch_details(ids)

    assert mock_post.call_count == 3
    seen = []
    for call in mock_post.call_args_list:
        query = call.kwargs["json"]["query"]
        batch_ids = re.findall(r'ppvContent\(id: "([^"]+)"\)', query)
        assert 0 < len(batch_ids) <= 50
        seen.extend(batch_ids)

    assert len(seen) == 120
    assert Counter(seen) == Counter(ids)
