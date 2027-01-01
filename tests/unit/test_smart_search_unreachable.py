"""smart_search exact 快速路徑：把「來源連不上」與「查無」分開記進 meta['unreachable_sources']。

替身只讓各來源丟我們自己的例外／回 Video／回 None，不模擬站方回應。
"""

import pytest

from core.scraper import smart_search
from core.scrapers.errors import SourceBlocked, SourceUnreachable
from core.scrapers.models import Video


def _answer(behavior):
    def search(number):
        if isinstance(behavior, Exception):
            raise behavior
        return behavior
    return search


@pytest.fixture
def chain(app_sandbox):
    def install(behaviors):
        app_sandbox.sources(**{sid: _answer(b) for sid, b in behaviors.items()})
        return app_sandbox.asked

    return install


def test_unreachable_listed_only_for_failed_sources(chain):
    calls = chain({"dmm": None, "javdb": SourceUnreachable("x"), "javbus": SourceBlocked("y")})
    meta = {}
    assert smart_search("SONE-205", meta=meta) == []
    assert meta["unreachable_sources"] == ["javdb", "javbus"]
    assert [sid for sid, _ in calls] == ["dmm", "javdb", "javbus"]


def test_all_none_leaves_meta_clean(chain):
    chain({"dmm": None, "javdb": None, "javbus": None})
    meta = {}
    assert smart_search("SONE-205", meta=meta) == []
    assert "unreachable_sources" not in meta


def test_other_exception_is_not_unreachable(chain):
    chain({"dmm": RuntimeError("boom"), "javdb": None, "javbus": None})
    meta = {}
    assert smart_search("SONE-205", meta=meta) == []
    assert "unreachable_sources" not in meta


def test_hit_returns_result_and_skips_meta(chain):
    chain({"dmm": SourceUnreachable("x"), "javdb": Video(number="SONE-205", title="t", source="javdb"), "javbus": None})
    meta = {}
    res = smart_search("SONE-205", meta=meta)
    assert [r["number"] for r in res] == ["SONE-205"]
    assert "unreachable_sources" not in meta
