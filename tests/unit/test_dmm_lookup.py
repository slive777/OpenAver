"""Unit tests for DMM batch lookup & context-local prefetch binding (TASK-227b-T2)."""
import pytest

from core import dmm_prefetched
from core import scraper as core_scraper
from core.scrapers import dmm as dmm_mod
from core.scrapers.dmm import DMMScraper, Facts
from core.scrapers.errors import SourceBlocked, SourceUnreachable
from core.scrapers.models import Video

pytestmark = pytest.mark.real_dmm_batch


def _make_video(number: str, title: str = "Title") -> Video:
    return Video(
        number=number,
        title=title,
        source="dmm",
        detail_url=f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={number.lower()}/",
    )


def _make_facts(number: str) -> Facts:
    return Facts(maker_content_id=number, series=None, label=None, directors=[])


def _detail_entry(number: str) -> tuple[Facts, Video]:
    return (_make_facts(number), _make_video(number, title=f"Film {number}"))


@pytest.fixture(autouse=True)
def _empty_shipped_table(monkeypatch):
    monkeypatch.setattr(dmm_mod, "_shipped_table_cache", {})


@pytest.mark.parametrize(
    "case",
    [
        "direct_other_film",
        "search_other_film",
        "direct_unparseable_accepted",
        "search_unparseable_rejected",
        "unpadded_unparseable_rejected",
    ],
)
def test_dmm_lookup_rejects_other_film(monkeypatch, case):
    """官方番號是別片（直對／搜尋）→ 不採用；直對解析不出→採用；搜尋解析不出→不採用。"""
    scraper = DMMScraper()
    anchor = "SONE-205"

    if case == "direct_other_film":
        target = "ABP-123"
        def fake_details(cids):
            out = {}
            if "sone00205" in cids:
                out["sone00205"] = _detail_entry(anchor)
            if "abp00123" in cids:
                out["abp00123"] = _detail_entry("OTHER-999")
            return out
        monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: fake_details(cids))
        monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: {k: None for k in keys})
        outcomes = scraper.search_many([anchor, target])
        assert anchor in outcomes and isinstance(outcomes[anchor], Video)
        assert outcomes[anchor].number == anchor
        assert outcomes.get(target) is None

    elif case == "search_other_film":
        target = "NWF-237"
        def fake_details(cids):
            out = {}
            if "sone00205" in cids:
                out["sone00205"] = _detail_entry(anchor)
            if "nwf00237" in cids:
                out["nwf00237"] = _detail_entry("OTHER-888")
            return out
        monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: fake_details(cids))
        monkeypatch.setattr(
            DMMScraper,
            "_search_content_ids",
            lambda self, keys: {k: ("nwf00237" if k == target else None) for k in keys},
        )
        outcomes = scraper.search_many([anchor, target])
        assert anchor in outcomes and isinstance(outcomes[anchor], Video)
        assert outcomes[anchor].number == anchor
        assert outcomes.get(target) is None

    elif case == "direct_unparseable_accepted":
        target = "MCSR-042"
        def fake_details(cids):
            out = {}
            if "sone00205" in cids:
                out["sone00205"] = _detail_entry(anchor)
            if "mcsr00042" in cids:
                out["mcsr00042"] = _detail_entry("MCSR-042-01")
            return out
        monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: fake_details(cids))
        monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: {k: None for k in keys})
        outcomes = scraper.search_many([anchor, target])
        assert anchor in outcomes and isinstance(outcomes[anchor], Video)
        assert outcomes[anchor].number == anchor
        assert target in outcomes and isinstance(outcomes[target], Video)
        assert outcomes[target].number == "MCSR-042-01"

    elif case == "search_unparseable_rejected":
        target = "NWF-237"
        def fake_details(cids):
            out = {}
            if "sone00205" in cids:
                out["sone00205"] = _detail_entry(anchor)
            if "1nwf00237" in cids:
                out["1nwf00237"] = _detail_entry("NWF-237-01")
            return out
        monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: fake_details(cids))
        monkeypatch.setattr(
            DMMScraper,
            "_search_content_ids",
            lambda self, keys: {k: ("1nwf00237" if k == target else None) for k in keys},
        )
        outcomes = scraper.search_many([anchor, target])
        assert anchor in outcomes and isinstance(outcomes[anchor], Video)
        assert outcomes[anchor].number == anchor
        assert outcomes.get(target) is None

    elif case == "unpadded_unparseable_rejected":
        target = "MIDD-357"
        def fake_details(cids):
            out = {}
            if "sone00205" in cids:
                out["sone00205"] = _detail_entry(anchor)
            if "midd357" in cids:
                out["midd357"] = _detail_entry("MIDD-357-01")
            return out
        monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: fake_details(cids))
        monkeypatch.setattr(DMMScraper, "_search_content_ids", lambda self, keys: {k: None for k in keys})
        outcomes = scraper.search_many([anchor, target])
        assert anchor in outcomes and isinstance(outcomes[anchor], Video)
        assert outcomes[anchor].number == anchor
        assert outcomes.get(target) is None


def test_dmm_lookup_same_as_single_search(monkeypatch):
    """預查綁定後 smart_search 結果與單部相同且不打 _fetch_by_id；離開 bound 即失效；JavBus 第一不預查；連不上問下一家。"""
    monkeypatch.setattr(core_scraper, "get_enabled_source_ids", lambda **kw: ["dmm", "javbus"])
    monkeypatch.setattr(core_scraper, "is_uncensored_mode_effective", lambda cfg: False)

    javbus_calls = []

    class FakeJavBus:
        def __init__(self, lang="zh-tw"):
            pass

        def search(self, number):
            javbus_calls.append(number)
            return None

    monkeypatch.setattr(core_scraper, "JavBusScraper", FakeJavBus)

    catalog = {
        "sone00205": _detail_entry("SONE-205"),
        "midd357": _detail_entry("MIDD-357"),
    }
    fetch_by_id_calls = []

    def fake_details(self, cids):
        return {cid: catalog[cid] for cid in cids if cid in catalog}

    def fake_search_ids(self, keys):
        return {k: None for k in keys}

    def fake_fetch_by_id(self, cid):
        fetch_by_id_calls.append(cid)
        entry = catalog.get(cid)
        return entry[1] if entry else None

    monkeypatch.setattr(DMMScraper, "fetch_details", fake_details)
    monkeypatch.setattr(DMMScraper, "_search_content_ids", fake_search_ids)
    monkeypatch.setattr(DMMScraper, "_fetch_by_id", fake_fetch_by_id)
    monkeypatch.setattr(DMMScraper, "_search_content_id", lambda self, num: None)

    numbers = ["SONE-205", "MIDD-357", "ZZZZ-999"]
    prefetched = core_scraper.prefetch_dmm(numbers)
    assert prefetched.outcomes, "prefetch_dmm outcomes 不得為空"
    for num in numbers:
        key = core_scraper.dmm_prefetch_key(num)
        assert key in prefetched.outcomes, f"{key} 應已登記在 outcomes"
    assert isinstance(prefetched.outcomes["SONE-205"], Video)
    assert isinstance(prefetched.outcomes["MIDD-357"], Video)
    assert prefetched.outcomes["ZZZZ-999"] is None

    # 未綁定跑單部基準
    unbound_results = {num: core_scraper.smart_search(num) for num in numbers}
    assert unbound_results["SONE-205"] and unbound_results["MIDD-357"]
    assert unbound_results["ZZZZ-999"] == []

    # 綁定後跑，斷言 _fetch_by_id 0 呼叫且逐鍵全等
    fetch_by_id_calls.clear()
    with dmm_prefetched.bound(prefetched.outcomes):
        bound_results = {num: core_scraper.smart_search(num) for num in numbers}
        # 巢狀 bound 取代不合併
        with dmm_prefetched.bound({"OTHER-001": None}):
            assert dmm_prefetched.lookup("SONE-205") == (False, None)
            assert dmm_prefetched.lookup("OTHER-001") == (True, None)
        assert dmm_prefetched.lookup("SONE-205")[0] is True

    assert fetch_by_id_calls == [], f"綁定後不應呼叫 _fetch_by_id: {fetch_by_id_calls}"
    assert bound_results == unbound_results

    # 離開 bound 後 lookup 回 (False, None)
    assert dmm_prefetched.lookup("SONE-205") == (False, None)

    # 連不上 → 問下一家；全查不到時 meta['unreachable_sources'] 含 dmm
    javbus_calls.clear()
    meta = {}
    with dmm_prefetched.bound({"SONE-205": SourceUnreachable}):
        res = core_scraper.smart_search("SONE-205", meta=meta)
    assert res == []
    assert "SONE-205" in javbus_calls
    assert "dmm" in meta.get("unreachable_sources", [])

    # JavBus 排第一 → search_many 0 呼叫
    search_many_calls = []
    monkeypatch.setattr(core_scraper, "get_enabled_source_ids", lambda **kw: ["javbus", "dmm"])
    monkeypatch.setattr(DMMScraper, "search_many", lambda self, nums: search_many_calls.append(list(nums)) or {})
    empty_prefetch = core_scraper.prefetch_dmm(["SONE-205", "MIDD-357"])
    assert empty_prefetch.keys == {}
    assert empty_prefetch.outcomes == {}
    assert search_many_calls == []


def test_dmm_lookup_blocked_keeps_hits_without_single_requests(monkeypatch):
    """中途被擋保留已命中、其餘標記 SourceBlocked、不打單部請求；60 個番號請求 ≤8 且每次 ≤50。"""
    scraper = DMMScraper()
    fetch_by_id_calls = []
    search_cid_calls = []
    monkeypatch.setattr(DMMScraper, "_fetch_by_id", lambda self, cid: fetch_by_id_calls.append(cid))
    monkeypatch.setattr(DMMScraper, "_search_content_id", lambda self, num: search_cid_calls.append(num))

    # ① 命中 SONE-205，② 打 MIDD-357 時被擋
    round_calls = []

    def fake_details_block(self, cids):
        round_calls.append(list(cids))
        if len(round_calls) == 1:
            return {"sone00205": _detail_entry("SONE-205")}
        raise SourceBlocked("DMM: HTTP 403")

    search_ids_calls = []

    def fake_search_ids_block(self, keys):
        search_ids_calls.append(list(keys))
        return {k: None for k in keys}

    monkeypatch.setattr(DMMScraper, "fetch_details", fake_details_block)
    monkeypatch.setattr(DMMScraper, "_search_content_ids", fake_search_ids_block)

    # 60+ 個測試用番號（觸發第 1 組第 ② 輪被擋後，第 2 組也不該送）
    batch_nums = ["SONE-205", "MIDD-357"] + [f"ABC-{i:03d}" for i in range(1, 59)]
    outcomes = scraper.search_many(batch_nums)

    assert isinstance(outcomes.get("SONE-205"), Video)
    assert outcomes["SONE-205"].number == "SONE-205"
    assert outcomes.get("MIDD-357") is SourceBlocked
    assert outcomes.get("ABC-001") is SourceBlocked
    assert outcomes.get("ABC-058") is SourceBlocked
    assert len(round_calls) == 2
    assert search_ids_calls == [], "被擋後不應再呼叫 ③ _search_content_ids"

    # 綁定後呼叫單部 search() → 命中直接回、被擋直接 raise，都不打單部請求
    with dmm_prefetched.bound(outcomes):
        hit = scraper.search("SONE-205")
        assert isinstance(hit, Video) and hit.number == "SONE-205"
        with pytest.raises(SourceBlocked):
            scraper.search("MIDD-357")

    assert fetch_by_id_calls == []
    assert search_cid_calls == []

    # 60 個番號正常跑完 ①②③④：總請求 ≤8、每次 ≤50、且每步都有真的跑到
    detail_batch_sizes = []
    search_batch_sizes = []

    def fake_details_60(self, cids):
        detail_batch_sizes.append(len(cids))
        out = {}
        for cid in cids:
            # 只有 cids 裡屬於 odd 前綴的第一輪直接命中；even 的在第二輪(不補零)命中；last 在第四輪命中
            if cid.startswith("aaa"):
                num = cid[3:].lstrip("0") or "0"
                out[cid] = _detail_entry(f"AAA-{num}")
            elif cid == "bbb101":
                out[cid] = _detail_entry("BBB-101")
            elif cid == "1ccc00201":
                out[cid] = _detail_entry("CCC-201")
        return out

    def fake_search_ids_60(self, keys):
        search_batch_sizes.append(len(keys))
        return {k: ("1ccc00201" if k == "CCC-201" else None) for k in keys}

    monkeypatch.setattr(DMMScraper, "fetch_details", fake_details_60)
    monkeypatch.setattr(DMMScraper, "_search_content_ids", fake_search_ids_60)

    nums_60 = [f"AAA-{i:03d}" for i in range(1, 59)] + ["BBB-101", "CCC-201"]
    assert len(nums_60) == 60
    res_60 = scraper.search_many(nums_60)

    total_reqs = len(detail_batch_sizes) + len(search_batch_sizes)
    assert total_reqs <= 8, f"總請求超過 8: details={detail_batch_sizes}, search={search_batch_sizes}"
    assert all(1 <= sz <= 50 for sz in detail_batch_sizes), detail_batch_sizes
    assert all(1 <= sz <= 50 for sz in search_batch_sizes), search_batch_sizes
    assert len(detail_batch_sizes) >= 4, f"①②④ 應全部跑到: {detail_batch_sizes}"
    assert len(search_batch_sizes) >= 1, "③ 應至少被呼叫一次"
    assert isinstance(res_60.get("AAA-001"), Video)
    assert isinstance(res_60.get("BBB-101"), Video), "② 不補零應命中 BBB-101"
    assert isinstance(res_60.get("CCC-201"), Video), "③→④ 搜尋應命中 CCC-201"

    # alias 壞掉（_search_content_ids 少放該鍵）→ 不登記，與明確查無（None）區分
    monkeypatch.setattr(DMMScraper, "fetch_details", lambda self, cids: {})
    monkeypatch.setattr(
        DMMScraper,
        "_search_content_ids",
        lambda self, keys: {k: None for k in keys if k != "BAD-001"},
    )
    partial_outcomes = scraper.search_many(["BAD-001", "MISS-002"])
    assert "BAD-001" not in partial_outcomes
    assert "MISS-002" in partial_outcomes and partial_outcomes["MISS-002"] is None
