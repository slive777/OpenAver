"""DMMProvider（175a-T5）：列表＋批次補詳情的行為。合成資料，不連外。"""
import concurrent.futures as cf
import copy
from unittest.mock import patch

import pytest

from core.scrapers.dmm import DMMScraper, Facts, ListResult
from core.scrapers.models import Video
from core.search_providers.dmm import DMMProvider
from core.search_providers.types import EntityRef, Kind, Window, WorkItem

# 175c-T8 / 227a-T2：DMM 列表多一次 fetch_facts / fetch_details；這些案只測部分行為，預設換成 {}＝官方番號走推導退路
pytestmark = pytest.mark.usefixtures("no_dmm_facts")


class SyncExecutor:
    def __init__(self, max_workers=None, **_):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def submit(self, fn, *args, **kwargs):
        fut = cf.Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except Exception as exc:  # noqa: BLE001
            fut.set_exception(exc)
        return fut


@pytest.fixture(autouse=True)
def sync_env(monkeypatch):
    monkeypatch.setattr(cf, "ThreadPoolExecutor", SyncExecutor)
    monkeypatch.setattr(cf, "as_completed", lambda fs, timeout=None: list(fs))
    monkeypatch.setattr("core.scrapers.dmm.rate_limit", lambda *a, **kw: None)


def _video(number, title="shallow", **kw):
    return Video(number=number, title=title, source="dmm", date="2024-01-01", **kw)


def _rows(n=2):
    """合成 list_contents rows：真格式 cid（假 cid 推不出 SONE-001）。"""
    return [{"id": f"sone{i:05d}", "title": "shallow"} for i in range(1, n + 1)]


def _num(cid):
    """測試用的 cid → 預期番號（字面對照，不呼叫 _content_id_to_number）。"""
    return {"sone00001": "SONE-001", "sone00002": "SONE-002", "sone00003": "SONE-003"}[cid]


def _shallow(cid):
    """provider 為該列組出的 shallow 卡的預期值（字面構造）。"""
    return Video(number=_num(cid), title="shallow", source="dmm",
                 detail_url=f"https://www.dmm.co.jp/digital/videoa/-/detail/=/cid={cid}/")


def _enriched(number):
    return _video(number, title="full", maker="Maker", series="S", director="D")


_NO_FACTS = Facts(None, None, None, [])


def _run(rows, fetch, w=Window(0, 20), status_cb=None, result_cb=None, **kw):
    with patch.object(DMMScraper, "list_contents", return_value=ListResult(rows, None, False)) as search, \
         patch.object(DMMScraper, "fetch_details", **fetch) as fetched:
        out = DMMProvider(DMMScraper()).run(Kind.KEYWORD, "q", w, status_callback=status_cb,
                                            result_callback=result_cb, **kw)
    return out, search, fetched


def test_dmm_seed_then_items_in_slot_order():
    rows = _rows(3)
    events = []
    out, _, _ = _run(rows, {"side_effect": lambda ids: {c: (_NO_FACTS, _enriched(_num(c))) for c in ids}},
                     result_cb=lambda s, d: events.append((s, copy.deepcopy(d))))
    assert [e for e in events if e[0] == -1] == [(-1, ["SONE-001", "SONE-002", "SONE-003"])]
    assert events[0][0] == -1
    assert sorted(e[0] for e in events[1:]) == [0, 1, 2]
    assert [c["number"] for c in out] == ["SONE-001", "SONE-002", "SONE-003"]
    assert all(c["title"] == "full" for c in out)


def test_dmm_search_passes_offset_for_load_more():
    out, search, _ = _run(_rows(1), {"return_value": {"sone00001": (_NO_FACTS, _enriched("SONE-001"))}}, w=Window(20, 15))
    search.assert_called_once_with("q", limit=15, offset=20)
    assert len(out) == 1


@pytest.mark.parametrize("missing", ["absent", "no_video"])
def test_dmm_detail_failure_falls_back_to_shallow_card(missing):
    rows = _rows(3)

    def list_page(q, *, limit, offset):
        return ListResult(rows[offset : offset + limit], None, offset + limit < len(rows))

    def fetch_batch(ids):
        out = {c: (_NO_FACTS, _video(_num(c), title=f"full-{c}")) for c in ids if c != "sone00002"}
        if missing == "no_video" and "sone00002" in ids:
            out["sone00002"] = (Facts("SONE-002V", None, None, []), None)
        return out

    provider = DMMProvider(DMMScraper())
    with patch.object(DMMScraper, "list_contents", side_effect=list_page), \
         patch.object(DMMScraper, "fetch_details", side_effect=fetch_batch) as batch_mock, \
         patch.object(DMMScraper, "_fetch_by_id", return_value=None) as single_mock:
        page1 = provider.search_keyword("q", Window(0, 2))
        page2 = provider.search_keyword("q", Window(2, 2))
        items = page1.items + page2.items
        cards = [provider.enrich(item, None).card for item in items]

    expected_num = "SONE-002V" if missing == "no_video" else "SONE-002"
    assert cards[0]["title"] == "full-sone00001"
    assert cards[2]["title"] == "full-sone00003"
    assert cards[1] == {**_shallow("sone00002").to_legacy_dict(), "number": expected_num}
    assert all(item.date == "" for item in items)
    assert batch_mock.call_count == 2
    assert single_mock.call_count == 0


def _enrich_item(cid, shallow, video=None):
    """直接 enrich 用的 WorkItem；ref＝(cid, 出卡的 Video, facts, actress_ids, maker_id)。"""
    return WorkItem(
        shallow.number, shallow.title, shallow.cover_url, shallow.date,
        None, "dmm", ref=(cid, video or shallow, None, frozenset(), None),
    )


def test_dmm_enrich_detail_card_carries_summary_and_rating():
    """詳情卡有簡介與評分 → 兩鍵都在；maker 空字串不被番號前綴補成片商。"""
    cid = "sone00001"
    shallow = _shallow(cid)
    # maker="" 且番號 SONE-001 對得到已知片商 S1——若誤走 build_card，maker 會變 S1
    detail = _video("SONE-001", title="full", maker="", summary="詳細簡介", rating=4.2)
    item = _enrich_item(cid, shallow, detail)
    entity = EntityRef(Kind.ACTOR, "actress-1", "女優A")

    card_keyword = DMMProvider(DMMScraper()).enrich(item, None).card
    card_entity = DMMProvider(DMMScraper()).enrich(item, entity).card

    for card in (card_keyword, card_entity):
        assert card["_summary"] == "詳細簡介"
        assert card["_rating"] == 4.2
        assert card["maker"] == ""


@pytest.mark.parametrize("case", ["rating_none", "shallow_none"])
def test_dmm_enrich_absent_fields_stay_absent(case):
    """來源沒給的欄位維持缺鍵（評分未知／淺卡），不得補空值。"""
    cid = "sone00001"
    shallow = _shallow(cid)
    entity = EntityRef(Kind.ACTOR, "actress-1", "女優A")

    if case == "rating_none":
        detail = _video("SONE-001", title="full", maker="", summary="有簡介無評分", rating=None)
        item = _enrich_item(cid, shallow, detail)
        card = DMMProvider(DMMScraper()).enrich(item, entity).card
        assert card["_summary"] == "有簡介無評分"
        assert "_rating" not in card
    else:
        item = _enrich_item(cid, shallow)
        card = DMMProvider(DMMScraper()).enrich(item, entity).card
        assert card == {**_shallow(cid).to_legacy_dict(), "_source": "dmm"}
        assert "_summary" not in card
        assert "_rating" not in card


