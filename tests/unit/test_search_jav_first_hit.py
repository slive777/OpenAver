"""search_jav(first_hit=True)：照順序問，第一家有就停；番號怪怪的才全部都問。"""
import pytest

from core.scraper import search_jav
from core.scrapers.models import Video


def found(source):
    return lambda number: Video(number=number, title=f"from {source}", source=source)


def test_first_hit_stops_asking(app_sandbox):
    app_sandbox.sources(dmm=found("dmm"), javbus=found("javbus"))
    card = search_jav("ABC-123", first_hit=True)
    assert card["title"] == card["original_title"] == "from dmm"
    assert "_mode" not in card
    assert app_sandbox.asked == [("dmm", "ABC-123")]


class TitledVideo(Video):
    """來源自己附了原文片名的卡片。"""
    def to_legacy_dict(self):
        return {**super().to_legacy_dict(), "original_title": "原文"}


def test_original_title_from_source_is_kept(app_sandbox):
    app_sandbox.sources(dmm=lambda number: TitledVideo(number=number, title="譯名", source="dmm"))
    assert search_jav("ABC-123", first_hit=True)["original_title"] == "原文"


def test_not_found_is_not_asked_all_over_again(app_sandbox):
    app_sandbox.sources(dmm=None, javbus=None)
    assert search_jav("ABC-123", first_hit=True) is None
    assert app_sandbox.asked == [("dmm", "ABC-123"), ("javbus", "ABC-123")]


@pytest.mark.parametrize("number,javbus_lang", [("SSIS-001-C", None), ("MKD-S85", "ja")])
def test_unusual_number_asks_every_source(app_sandbox, number, javbus_lang):
    app_sandbox.sources(dmm=found("dmm"), javbus=found("javbus"))
    card = search_jav(number, first_hit=True, javbus_lang=javbus_lang)
    assert card["title"] == "from dmm"
    assert [source for source, _ in app_sandbox.asked] == ["dmm", "javbus"]
