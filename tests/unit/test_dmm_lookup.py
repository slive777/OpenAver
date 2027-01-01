"""Unit tests for DMM batch lookup & context-local prefetch binding (TASK-227b-T2).

DMM 型錄換在 `fetch_details`（cid → 我們自己的 Facts／Video）與 `_search_content_ids`（番號 → cid）。
後者沒有公開名字，但再往下就是 GraphQL 回應（不捏造），所以留著。
"""
import pytest

from core import dmm_prefetched
from core import scraper as core_scraper
from core.scrapers import JavBusScraper
from core.scrapers import dmm as dmm_mod
from core.scrapers.dmm import DMMScraper, Facts
from core.scrapers.errors import SourceBlocked, SourceUnreachable
from core.scrapers.models import Video

pytestmark = pytest.mark.real_dmm_batch


def _detail_entry(number: str) -> tuple[Facts, Video]:
    return (Facts(maker_content_id=number, series=None, label=None, directors=[]),
            Video(number=number, title=f"Film {number}", source="dmm"))


@pytest.fixture(autouse=True)
def _empty_shipped_table(monkeypatch):
    monkeypatch.setattr(dmm_mod, "_shipped_table_cache", {})


@pytest.fixture
def catalog(monkeypatch):
    """`catalog(cid=官方番號, search={番號: cid})`；沒列的番號搜尋回「查無」。回傳每一輪問的 cid 清單。"""
    def install(search=None, **numbers):
        rounds = []
        def fetch_details(self, cids):
            rounds.append(list(cids))
            return {cid: _detail_entry(numbers[cid]) for cid in cids if cid in numbers}
        monkeypatch.setattr(DMMScraper, "fetch_details", fetch_details)
        monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: {k: (search or {}).get(k) for k in keys})
        return rounds
    return install


@pytest.fixture
def single_lookups(monkeypatch):
    """單部查詢送了幾次（回答同型錄的 SONE-205、MIDD-357）。"""
    calls = []
    numbers = {"sone00205": "SONE-205", "midd357": "MIDD-357"}
    def fetch_by_id(self, cid):
        calls.append(cid)
        return _detail_entry(numbers[cid])[1] if cid in numbers else None
    monkeypatch.setattr(DMMScraper, "_fetch_by_id", fetch_by_id)
    monkeypatch.setattr(DMMScraper, "_search_content_id", lambda self, number: calls.append(number))
    return calls


@pytest.mark.parametrize("target,cid,official,searched,accepted", [
    ("ABP-123", "abp00123", "OTHER-999", False, False),
    ("NWF-237", "nwf00237", "OTHER-888", True, False),
    ("MCSR-042", "mcsr00042", "MCSR-042-01", False, True),
    ("NWF-237", "1nwf00237", "NWF-237-01", True, False),
    ("MIDD-357", "midd357", "MIDD-357-01", False, False),
], ids=["direct_other_film", "search_other_film", "direct_unparseable_accepted", "search_unparseable_rejected",
        "unpadded_unparseable_rejected"])
def test_dmm_lookup_rejects_other_film(catalog, target, cid, official, searched, accepted):
    """官方番號是別片（直對／搜尋）→ 不採用；直對解析不出→採用；搜尋解析不出→不採用。"""
    catalog(search={target: cid} if searched else None, sone00205="SONE-205", **{cid: official})
    outcomes = DMMScraper().search_many(["SONE-205", target])
    assert outcomes["SONE-205"].number == "SONE-205"
    assert (outcomes[target].number if accepted else outcomes.get(target)) == (official if accepted else None)


def test_dmm_lookup_same_as_single_search(app_sandbox, catalog, single_lookups, monkeypatch):
    """預查綁定後 smart_search 結果與單部相同且不再送單部查詢；離開 bound 即失效；JavBus 第一不預查；連不上問下一家。"""
    app_sandbox.enable_sources("dmm", "javbus")
    javbus_asked = []
    monkeypatch.setattr(JavBusScraper, "search", lambda self, number: javbus_asked.append(number))
    batches = catalog(sone00205="SONE-205", midd357="MIDD-357")
    numbers = ["SONE-205", "MIDD-357", "ZZZZ-999"]

    prefetched = core_scraper.prefetch_dmm(numbers)
    one_by_one = {num: core_scraper.smart_search(num) for num in numbers}
    assert one_by_one["SONE-205"] and one_by_one["MIDD-357"] and one_by_one["ZZZZ-999"] == []

    single_lookups.clear()
    with dmm_prefetched.bound(prefetched.outcomes):
        assert {num: core_scraper.smart_search(num) for num in numbers} == one_by_one
    assert single_lookups == []
    assert dmm_prefetched.lookup("SONE-205") == (False, None)

    # 連不上 → 問下一家；全查不到時 meta 說得出是 DMM 連不上
    javbus_asked.clear()
    meta = {}
    with dmm_prefetched.bound({"SONE-205": SourceUnreachable}):
        assert core_scraper.smart_search("SONE-205", meta=meta) == []
    assert javbus_asked == ["SONE-205"] and meta["unreachable_sources"] == ["dmm"]

    # JavBus 排第一 → 不預查
    batches.clear()
    app_sandbox.enable_sources("javbus", "dmm")
    assert core_scraper.prefetch_dmm(["SONE-205", "MIDD-357"]) == ({}, {})
    assert batches == []


def test_blocked_midway_keeps_hits_and_stops_asking(catalog, single_lookups, monkeypatch):
    """第 ② 輪被擋：已命中的留著、其餘標 SourceBlocked；之後逐部搜尋也不再送單部請求。"""
    rounds, searched = [], []
    def fetch_details(self, cids):
        rounds.append(list(cids))
        if len(rounds) > 1:
            raise SourceBlocked("DMM: HTTP 403")
        return {"sone00205": _detail_entry("SONE-205")}
    monkeypatch.setattr(DMMScraper, "fetch_details", fetch_details)
    monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: searched.append(keys) or {})

    scraper = DMMScraper()
    outcomes = scraper.search_many(["SONE-205", "MIDD-357"] + [f"ABC-{i:03d}" for i in range(1, 59)])  # 兩組
    assert outcomes.pop("SONE-205").number == "SONE-205"
    assert len(outcomes) == 59 and set(outcomes.values()) == {SourceBlocked}
    assert len(rounds) == 2 and searched == []

    with dmm_prefetched.bound({**outcomes, "SONE-205": _detail_entry("SONE-205")[1]}):
        assert scraper.search("SONE-205").number == "SONE-205"
        with pytest.raises(SourceBlocked):
            scraper.search("MIDD-357")
    assert single_lookups == []


def test_sixty_numbers_take_few_requests(catalog, monkeypatch):
    """60 個番號跑完 ①②③④：請求 ≤8、每次 ≤50；不補零（②）與搜尋到的（③→④）都要命中。"""
    numbers = [f"AAA-{i:03d}" for i in range(1, 59)] + ["BBB-101", "CCC-201"]
    rounds = catalog(search={"CCC-201": "1ccc00201"}, bbb101="BBB-101", **{"1ccc00201": "CCC-201"},
                     **{f"aaa{i:05d}": f"AAA-{i:03d}" for i in range(1, 59)})
    searches = []
    answer = DMMScraper._search_content_ids
    monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: searches.append(list(keys)) or answer(self, keys))
    outcomes = DMMScraper().search_many(numbers)
    assert {number: video.number for number, video in outcomes.items()} == {number: number for number in numbers}
    assert len(rounds) + len(searches) <= 8
    assert all(1 <= len(batch) <= 50 for batch in rounds + searches)


def test_number_missing_from_search_reply_is_not_recorded_as_not_found(catalog, monkeypatch):
    """搜尋回應少了那一格（≠ 明確查無）→ 不登記，之後照常單部查。"""
    catalog()
    monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: {k: None for k in keys if k != "BAD-001"})
    assert DMMScraper().search_many(["BAD-001", "MISS-002"]) == {"MISS-002": None}
