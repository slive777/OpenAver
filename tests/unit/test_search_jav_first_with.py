"""首擊來源順序與停止條件；來源只回傳自家的 Video。"""
import pytest

from core.scraper import search_jav, search_jav_first_with, smart_search
from core.scrapers.javbus import JavBusScraper
from core.scrapers.models import Video

SIDS = ["dmm", "javbus", "jav321", "javdb"]


def _found(sid, *sample_images):
    return lambda number: Video(number=number, title=sid, source=sid, sample_images=list(sample_images))


def _has_samples(card):
    return bool(card.get("sample_images"))


def _asked(app_sandbox):
    return [sid for sid, _ in app_sandbox.asked]


@pytest.mark.parametrize("first_has_samples", [False, True])
def test_first_with_skips_no_sample_and_stops(app_sandbox, first_has_samples):
    app_sandbox.sources(dmm=_found("dmm", *(["a"] if first_has_samples else [])),
                        javbus=_found("javbus", "b"), jav321=_found("jav321", "c"), javdb=None)

    result = search_jav_first_with("ABC-123", _has_samples)

    expected = ["dmm"] if first_has_samples else ["dmm", "javbus"]
    assert result["title"] == expected[-1]
    assert _asked(app_sandbox) == expected


@pytest.mark.parametrize("found", [True, False])
def test_first_with_all_no_sample_returns_first_card(app_sandbox, found):
    app_sandbox.sources(**{sid: _found(sid) if found else None for sid in SIDS})

    result = search_jav_first_with("ABC-123", _has_samples)

    assert (result and result["title"]) == ("dmm" if found else None)
    assert _asked(app_sandbox) == SIDS


def test_first_hit_with_javbus_lang_stays_first_hit(app_sandbox, monkeypatch):
    app_sandbox.sources(dmm=None, javbus=None, jav321=None, javdb=None)
    langs = []
    monkeypatch.setattr(JavBusScraper, "search", lambda self, number: (
        app_sandbox.asked.append(("javbus", number)) or langs.append(self.lang) or _found("javbus")(number)))

    result = search_jav("ABC-123", source="auto", javbus_lang="zh-tw", first_hit=True)
    search_jav("ABC-123", source="auto", javbus_lang="en", first_hit=True)

    assert (result["title"], result["original_title"]) == ("javbus", "javbus")
    assert _asked(app_sandbox) == ["dmm", "javbus"] * 2
    assert langs == ["zh-tw", "en"]


@pytest.mark.parametrize("query,uncensored", [("ABC-123", False), ("FC2-PPV-1234567", False), ("ABC-123", True)])
def test_candidate_order_matches_smart_search_first_hit(app_sandbox, query, uncensored):
    # 無碼模式＝有碼來源一家都沒開
    app_sandbox.sources(**({"d2pass": None} if uncensored else dict.fromkeys(SIDS)))
    search_jav_first_with(query, lambda card: True)
    first_with = list(app_sandbox.asked)
    app_sandbox.asked.clear()

    smart_search(query, uncensored_mode=uncensored)

    assert first_with == app_sandbox.asked
    assert first_with
    if query.startswith("FC2"):
        assert "javdb" not in _asked(app_sandbox)
