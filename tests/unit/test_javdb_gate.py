import threading
from types import SimpleNamespace

import pytest

from core.scrapers import javdb, javdb_api, javdb_gate


def test_gate_slots_never_overlap_and_respect_interval():
    assert javdb_gate.current_interval() == 0
    javdb_gate.configure(0.05)
    intervals = []
    barrier = threading.Barrier(6)

    def worker():
        barrier.wait()
        with javdb_gate.slot():
            start = javdb_gate._now()
            threading.Event().wait(0.01)
            intervals.append((start, javdb_gate._now()))

    threads = [threading.Thread(target=worker) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()
    intervals.sort()
    assert len(intervals) == 6
    for (_, end), (start, _) in zip(intervals, intervals[1:]):
        assert start - end >= 0.045


def test_gate_released_after_exception():
    javdb_gate.configure(0.05)
    with pytest.raises(ValueError):
        with javdb_gate.slot():
            raise ValueError
    before = javdb_gate._now()
    with javdb_gate.slot():
        assert javdb_gate._now() - before >= 0.045


@pytest.mark.parametrize('sink', ['signed_get', 'get_html', 'api_login'])
def test_sinks_hold_gate(monkeypatch, sink):
    javdb_gate.configure(0.05)
    calls = []

    def transport(*args, **kwargs):
        start = javdb_gate._now()
        calls.append((start, javdb_gate._now()))
        return SimpleNamespace(status_code=404)

    if sink == 'signed_get':
        monkeypatch.setattr(javdb_api.requests, 'get', transport)
        invoke = lambda: javdb_api._signed_get('https://example.com', '/x', {}, timeout=1, token=None)
    elif sink == 'api_login':
        monkeypatch.setattr(javdb_api.requests, 'post', transport)
        def invoke():
            with pytest.raises(javdb_api.SourceUnreachable):
                javdb_api.api_login('user', 'pw-SECRET-123')
    else:
        monkeypatch.setattr(javdb, 'CURL_CFFI_AVAILABLE', True)
        monkeypatch.setattr(javdb.curl_requests, 'get', transport)
        scraper = javdb.JavDBScraper.__new__(javdb.JavDBScraper)
        scraper.config = SimpleNamespace(user_agent='test')
        monkeypatch.setattr(scraper, '_proxy_kwargs', lambda: {})
        monkeypatch.setattr(javdb, '_resolve_proxies', lambda url: None)
        invoke = lambda: scraper._get_html('https://example.com/x')
    invoke()
    invoke()
    assert calls[1][0] - calls[0][1] >= 0.045


def test_gate_recheck_blocks_queued_request(javdb_logged_in, monkeypatch):
    from contextlib import contextmanager
    from unittest.mock import MagicMock
    from core.scrapers import javdb_auth
    token, _ = javdb_logged_in
    @contextmanager
    def slot():
        javdb_auth.mark_disabled(token)
        yield
    get = MagicMock()
    monkeypatch.setattr(javdb_gate, "slot", slot)
    monkeypatch.setattr(javdb_api.requests, "get", get)
    with pytest.raises(javdb_api.JavdbLoginRejected):
        javdb_api._signed_get("https://example.com", "/x", {}, timeout=1, token=token)
    assert get.call_count == 0
