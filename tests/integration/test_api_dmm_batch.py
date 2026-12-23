"""Integration tests for POST /api/search/dmm-batch and GET /api/search/stream?dmm=..."""
import pytest

from core.scrapers.dmm import DMMScraper
from core.scrapers.errors import SourceBlocked
from core.scrapers.models import Actress, Video

pytestmark = pytest.mark.usefixtures("empty_library_makers")

_HIT_NUMBER = "SONE-205"
_MISS_NUMBER = "MISS-001"
_BLOCKED_NUMBER = "BLKD-002"
_FC2_NUMBER = "FC2-PPV-1234567"


def _make_dmm_video(number: str = _HIT_NUMBER) -> Video:
    # maker intentionally left blank: build_card resolves maker, so a batch
    # endpoint that bypasses smart_search would differ from the stream card.
    return Video(
        number=number,
        title="Sample DMM Title",
        actresses=[Actress(name="Sample Actress")],
        date="2025-01-15",
        maker="",
        cover_url="https://pics.dmm.co.jp/mono/movie/adult/sone205/sone205pl.jpg",
        tags=["Drama"],
        source="dmm",
        detail_url="https://www.dmm.co.jp/digital/videoa/-/detail/=/cid=sone00205/",
        director="Sample Director",
        duration=120,
        label="S1 NO.1 STYLE",
        series="Sample Series",
        sample_images=["https://pics.dmm.co.jp/digital/video/sone00205/sone00205-1.jpg"],
    )


def _make_javbus_video(number: str = _HIT_NUMBER) -> Video:
    return Video(
        number=number,
        title="Sample JavBus Title",
        actresses=[Actress(name="JavBus Actress")],
        date="2025-01-15",
        maker="S1 NO.1 STYLE",
        cover_url="https://www.javbus.com/pics/cover/sample.jpg",
        tags=["Drama"],
        source="javbus",
        detail_url="https://www.javbus.com/SONE-205",
    )


def _setup_sources(monkeypatch, hit_video: Video):
    dmm_calls = {"fetch": 0, "search_cid": 0}
    javbus_calls = {"search": 0}

    def fake_search_content_id(self, number: str):
        dmm_calls["search_cid"] += 1
        return "sone00205"

    def fake_fetch_by_id(self, content_id: str):
        dmm_calls["fetch"] += 1
        return hit_video

    class FakeJavBusScraper:
        def __init__(self, lang="zh-tw"):
            self.lang = lang

        def search(self, number: str):
            javbus_calls["search"] += 1
            return _make_javbus_video(number)

    monkeypatch.setattr(DMMScraper, "_search_content_id", fake_search_content_id)
    monkeypatch.setattr(DMMScraper, "_fetch_by_id", fake_fetch_by_id)
    monkeypatch.setattr("core.scraper.get_enabled_source_ids", lambda **kw: ["dmm", "javbus"])
    monkeypatch.setattr("core.scraper.JavBusScraper", FakeJavBusScraper)
    return dmm_calls, javbus_calls


def _stream_result_event(client, parse_sse_events, params: dict) -> dict:
    resp = client.get("/api/search/stream", params=params)
    assert resp.status_code == 200
    events = parse_sse_events(resp.text)
    results = [e for e in events if e.get("type") == "result"]
    assert len(results) == 1
    return results[0]


def test_dmm_batch_card_same_as_stream(client, parse_sse_events, monkeypatch):
    hit_video = _make_dmm_video(_HIT_NUMBER)
    dmm_calls, javbus_calls = _setup_sources(monkeypatch, hit_video)

    # Stream baseline (no dmm param)
    stream_event = _stream_result_event(client, parse_sse_events, {"q": _HIT_NUMBER})
    stream_data = stream_event.get("data") or []
    assert len(stream_data) > 0
    assert dmm_calls["fetch"] + dmm_calls["search_cid"] > 0

    # Reset counters for batch call
    dmm_calls["fetch"] = 0
    dmm_calls["search_cid"] = 0
    javbus_calls["search"] = 0

    search_many_calls = []

    def fake_search_many(self, numbers):
        recorded = list(numbers)
        search_many_calls.append(recorded)
        return {
            _HIT_NUMBER: hit_video,
            _MISS_NUMBER: None,
            _BLOCKED_NUMBER: SourceBlocked,
        }

    monkeypatch.setattr(DMMScraper, "search_many", fake_search_many)

    resp = client.post(
        "/api/search/dmm-batch",
        json={"numbers": [_HIT_NUMBER, _MISS_NUMBER, _BLOCKED_NUMBER, _FC2_NUMBER]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert set(body.keys()) == {"results"}
    results = body["results"]

    # Hit matches stream card verbatim, without single-item DMM or JavBus calls
    assert results[_HIT_NUMBER]["status"] == "hit"
    assert results[_HIT_NUMBER]["data"] == stream_data[0]
    assert dmm_calls["fetch"] == 0
    assert dmm_calls["search_cid"] == 0

    # Miss and mid-batch blocked (unreachable) never trigger fallback scrapers
    assert results[_MISS_NUMBER] == {"status": "miss"}
    assert results[_BLOCKED_NUMBER] == {"status": "unreachable"}
    assert javbus_calls["search"] == 0

    # FC2 is not prefetched via DMM, so omitted from results
    assert _FC2_NUMBER not in results

    # 51 items -> 422 and search_many not called
    search_many_calls.clear()
    over_limit = [f"SONE-{i:03d}" for i in range(51)]
    resp_422 = client.post("/api/search/dmm-batch", json={"numbers": over_limit})
    assert resp_422.status_code == 422
    assert len(search_many_calls) == 0


@pytest.mark.parametrize("dmm_param", ["miss", "unreachable"])
def test_stream_dmm_param_skips_dmm(client, parse_sse_events, monkeypatch, dmm_param):
    hit_video = _make_dmm_video(_HIT_NUMBER)
    dmm_calls, javbus_calls = _setup_sources(monkeypatch, hit_video)

    # With dmm param: DMM single-item requests are skipped, next source is queried
    event_skip = _stream_result_event(
        client,
        parse_sse_events,
        {"q": _HIT_NUMBER, "dmm": dmm_param},
    )
    assert dmm_calls["fetch"] == 0
    assert dmm_calls["search_cid"] == 0
    assert javbus_calls["search"] == 1
    assert event_skip["data"][0]["source"] == "javbus"

    # Follow-up request without dmm param still queries DMM normally
    dmm_calls["fetch"] = 0
    dmm_calls["search_cid"] = 0
    javbus_calls["search"] = 0
    event_normal = _stream_result_event(
        client,
        parse_sse_events,
        {"q": _HIT_NUMBER},
    )
    assert dmm_calls["fetch"] + dmm_calls["search_cid"] > 0
    assert event_normal["data"][0]["source"] == "dmm"
