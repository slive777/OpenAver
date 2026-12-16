from unittest.mock import patch

import pytest

from core.scrapers.actress import orchestrator


@pytest.fixture(autouse=True)
def clear_cache():
    orchestrator._cache.clear()
    yield
    orchestrator._cache.clear()


def test_summarize_sources_outputs():
    from core.scrapers.actress.fetch_outcome import summarize_sources

    assert summarize_sources(None) is None
    assert summarize_sources({}) is None
    assert summarize_sources({"wiki": "ok", "xcity": "timeout"}) is None
    assert summarize_sources({"wiki": "unknown", "xcity": "timeout", "graphis": "not_found"}) == {
        "wiki": "unreachable", "xcity": "timeout", "graphis": "not_found", "avbase": "unreachable"
    }


def test_transient_failure_not_cached():
    names = ("wiki", "xcity", "graphis", "avbase")
    for status_value, expected_calls in (("unreachable", 2), ("timeout", 2), ("unknown", 2), ("not_found", 1)):
        orchestrator._cache.clear()
        status = dict.fromkeys(names, status_value)
        sources = orchestrator._FetchedSources(
            {**dict.fromkeys(names), "gfriends": "https://example.invalid/photo.jpg"}, status=status
        )
        with patch("core.scrapers.actress.orchestrator._fetch_all_sources", return_value=sources) as fetch:
            first = orchestrator.get_actress_profile("測試")
            second = orchestrator.get_actress_profile("測試")
        assert fetch.call_count == expected_calls
        assert first.source_status == first.data["source_status"] == status
        assert second.source_status == second.data["source_status"] == status
