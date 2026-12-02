"""smart_search exact 快速路徑：把「來源連不上」與「查無」分開記進 meta['unreachable_sources']。

替身只讓我們自己的 search_jav_single_source raise／回 None，不模擬站方回應。
"""

import pytest

import core.scraper as sc
from core.scrapers.errors import SourceBlocked, SourceUnreachable


@pytest.fixture
def chain(monkeypatch):
    monkeypatch.setattr(sc, "is_uncensored_route", lambda target: False)
    monkeypatch.setattr(sc.metatube_state, "routing_availability_map", lambda: {})
    monkeypatch.setattr(sc, "get_enabled_source_ids", lambda availability_map=None: ["dmm", "javdb", "javbus"])

    def install(behaviors):
        calls = []

        def fake(number, sid, *a, **kw):
            calls.append((sid, kw.get("surface_access_errors")))
            b = behaviors[sid]
            if isinstance(b, Exception):
                raise b
            return b

        monkeypatch.setattr(sc, "search_jav_single_source", fake)
        return calls

    return install


def test_unreachable_listed_only_for_failed_sources(chain):
    calls = chain({"dmm": None, "javdb": SourceUnreachable("x"), "javbus": SourceBlocked("y")})
    meta = {}
    assert sc.smart_search("SONE-205", meta=meta) == []
    assert meta["unreachable_sources"] == ["javdb", "javbus"]
    assert all(flag is True for _, flag in calls)


def test_all_none_leaves_meta_clean(chain):
    chain({"dmm": None, "javdb": None, "javbus": None})
    meta = {}
    assert sc.smart_search("SONE-205", meta=meta) == []
    assert "unreachable_sources" not in meta


def test_other_exception_is_not_unreachable(chain):
    chain({"dmm": RuntimeError("boom"), "javdb": None, "javbus": None})
    meta = {}
    assert sc.smart_search("SONE-205", meta=meta) == []
    assert "unreachable_sources" not in meta


def test_hit_returns_result_and_skips_meta(chain):
    chain({"dmm": SourceUnreachable("x"), "javdb": {"number": "SONE-205", "title": "t"}, "javbus": None})
    meta = {}
    res = sc.smart_search("SONE-205", meta=meta)
    assert [r["number"] for r in res] == ["SONE-205"]
    assert "unreachable_sources" not in meta
