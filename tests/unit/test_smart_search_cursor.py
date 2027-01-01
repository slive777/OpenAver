"""175d-T5：smart_search 層的續頁（CD-175d-9）。

走真的 smart_search → 接力 → provider；站上清單換在爬蟲類別的方法（回我們自己的番號／片），不模擬任何站方回應（BE-TEST-43）。
「不准呼叫」量呼叫記錄，零呼叫案配一個 offset=0 的對照（BE-TEST-23／46）。
"""

import pytest

from core.scraper import smart_search
from core.scrapers.dmm import DMMScraper, ListResult
from core.scrapers.jav321 import JAV321Scraper
from core.scrapers.javbus import JavBusScraper
from core.scrapers.models import Video
from core.search_providers import cursor as cursor_codec

pytestmark = pytest.mark.usefixtures("no_entity_lookup", "no_dmm_facts")

TOKEN = cursor_codec.encode(cursor_codec.Token("javbus", "keyword"))


@pytest.fixture
def env(app_sandbox, monkeypatch):
    """JavBus（能做前綴）與 jav321 開著；JavBus 清單永遠空，jav321 關鍵字有一部。回問過誰的記錄。"""
    asked = []

    def ids(_self, keyword, page=1, search_type=0, uncensored=False):
        asked.append(("javbus-prefix" if search_type == 1 else "javbus-keyword"))
        return []

    def by_keyword(_self, keyword, limit=20):
        asked.append("jav321")
        return [Video(number="J-1", title="t J-1", source="jav321")]

    monkeypatch.setattr(JavBusScraper, "get_ids_from_search", ids)
    monkeypatch.setattr(JAV321Scraper, "search_by_keyword", by_keyword)
    app_sandbox.enable_sources("javbus", "jav321")
    return asked


# ================================================================ CD-9：offset>0 不退路
def test_load_more_on_exhausted_prefix_does_not_fall_back(env):
    assert smart_search("MIDV", limit=20, offset=20, cursor=TOKEN) == []
    assert env and set(env) == {"javbus-prefix"}


def test_first_page_exhausted_prefix_still_falls_back_in_order(env):
    """對照：offset=0 時退路照舊（先女優、再 jav321）。"""
    out = smart_search("MIDV", limit=20, offset=0)
    assert [c["number"] for c in out] == ["J-1"] and out[0]["_mode"] == "keyword"
    assert env.index("javbus-prefix") < env.index("javbus-keyword") < env.index("jav321")


# ================================================================ cursor／meta 轉傳


def test_fallback_actress_gets_the_same_meta_and_its_write_is_final(env, app_sandbox, monkeypatch):
    """prefix 查無 → 退到 actress：呼叫端的 meta 拿到最後回答者（這裡是 DMM）寫的續頁 token。"""
    app_sandbox.enable_sources("javbus", "dmm", "jav321")
    monkeypatch.setattr(DMMScraper, "list_contents",
                        lambda self, *a, **kw: ListResult([{"id": "midv00001", "title": "t"}], None, False))
    meta = {"has_more": True}
    out = smart_search("MIDV", offset=0, meta=meta)
    assert out and out[0]["_mode"] == "actress"
    assert meta["answered_by"] == "dmm" and cursor_codec.decode(meta["cursor"]).p == "dmm"
