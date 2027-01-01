"""搜尋要問哪幾家、聽誰的。來源的回答是我們自己的 Video，不連外。"""
import pytest

from core.cf_transport import CfTransportUnavailable
from core.config import load_config
from core.scraper import search_actress, search_jav, smart_search
from core.scrapers import DMMScraper, JavBusScraper
from core.scrapers.errors import SourceUnreachable
from core.scrapers.models import Video

pytestmark = pytest.mark.usefixtures("no_entity_lookup", "no_dmm_facts")


def found(source):
    return lambda number: Video(number=number, title=f"from {source}", source=source)


def test_date_number_goes_to_uncensored_sources(app_sandbox):
    app_sandbox.sources(javbus=found("javbus"), d2pass=found("d2pass"))
    [card] = smart_search("120415_201")
    assert (card["_mode"], card["_source"]) == ("uncensored", "d2pass")


@pytest.mark.parametrize("order", [("javbus", "dmm"), ("dmm", "javbus")])
def test_first_source_in_user_order_wins_the_card(app_sandbox, order):
    app_sandbox.sources(**{source: found(source) for source in order})
    assert search_jav("SONE-205")["title"] == f"from {order[0]}"


def test_switched_off_dmm_is_not_asked_by_name_search(app_sandbox, monkeypatch):
    """DMM 排在 JavBus 前面但關著：女優名搜尋不問它，直接拿 JavBus 的。"""
    app_sandbox.sources(dmm=None, javbus=found("javbus"))
    app_sandbox.write_config(sources=[
        {**row, "enabled": row["id"] == "javbus"} for row in load_config()["sources"]])
    dmm_asked = []
    monkeypatch.setattr(DMMScraper, "list_contents", lambda self, *a, **k: dmm_asked.append(a) or ([], 0))
    monkeypatch.setattr(JavBusScraper, "get_ids_from_search", lambda self, *a, **k: ["SONE-205"])
    assert [card["number"] for card in search_actress("未歩なな", limit=1)] == ["SONE-205"]
    assert dmm_asked == []


def test_fc2_javten_is_asked_only_when_picked(app_sandbox):
    """FC2-javten 要開視窗過驗證，只在使用者指定時才問；自動搜尋照樣拿到 FC2 官方站的。"""
    app_sandbox.sources(**{"fc-javten": found("fc-javten"), "fc2": found("fc2")})
    assert search_jav("FC2-PPV-1234567", source="auto")["_source"] == "fc2"
    assert "fc-javten" not in dict(app_sandbox.asked)
    assert search_jav("FC2-PPV-1234567", source="fc-javten")["_source"] == "fc-javten"


@pytest.mark.parametrize("error", [None, TimeoutError("timeout"), SourceUnreachable("offline"), CfTransportUnavailable("no window")])
def test_exact_search_moves_on_to_the_next_source(app_sandbox, error):
    """第一家查無、逾時、連不上、要開視窗才能過驗證：都要接著問下一家。"""
    def no_answer(number):
        if error:
            raise error

    app_sandbox.sources(dmm=no_answer, javbus=found("javbus"))
    [card] = smart_search("HMN-706")
    assert card["_source"] == "javbus"
    assert app_sandbox.asked == [("dmm", "HMN-706"), ("javbus", "HMN-706")]
