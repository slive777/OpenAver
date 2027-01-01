"""POST /api/search/dmm-batch（整批預查 DMM）與 GET /api/search/stream?dmm=…（已經問過 DMM，別再問）。"""
import pytest

from core.scrapers.dmm import DMMScraper
from core.scrapers.errors import SourceBlocked
from core.scrapers.models import Actress, Video

pytestmark = pytest.mark.usefixtures("empty_library_makers")

HIT, MISS, BLOCKED, FC2 = "SONE-205", "MISS-001", "BLKD-002", "FC2-PPV-1234567"
REAL_DMM_SEARCH = DMMScraper.search

# 片商故意留白：單部搜尋會依番號補上，整批預查若自己組卡片就會跟它不一樣。
DMM_VIDEO = Video(
    number=HIT, title="Sample DMM Title", actresses=[Actress(name="Sample Actress")], date="2025-01-15", maker="",
    cover_url="https://pics.dmm.co.jp/mono/movie/adult/sone205/sone205pl.jpg", tags=["Drama"], source="dmm",
    detail_url="https://www.dmm.co.jp/digital/videoa/-/detail/=/cid=sone00205/", director="Sample Director",
    duration=120, label="S1 NO.1 STYLE", series="Sample Series",
    sample_images=["https://pics.dmm.co.jp/digital/video/sone00205/sone00205-1.jpg"])


@pytest.fixture
def dmm_requests(app_sandbox):
    """真的往外送的請求網址（一律連不上；JavBus 已換成不連外，所以只可能是 DMM）。"""
    urls = []
    app_sandbox.sources(dmm=lambda number: DMM_VIDEO, javbus=lambda number: Video(number=number, source="javbus"))
    app_sandbox.images(lambda url: urls.append(url))
    return urls


@pytest.fixture
def stream_card(client, parse_sse_events):
    def ask(**params):
        response = client.get("/api/search/stream", params={"q": HIT, **params})
        [result] = [event for event in parse_sse_events(response.text) if event.get("type") == "result"]
        return result["data"][0]
    return ask


def test_dmm_batch_card_same_as_stream(client, app_sandbox, dmm_requests, stream_card, monkeypatch):
    single = stream_card()
    assert single["source"] == "dmm"
    app_sandbox.asked.clear()

    monkeypatch.setattr(DMMScraper, "search", REAL_DMM_SEARCH)  # 要看它拿不拿整批的結果來用
    monkeypatch.setattr(DMMScraper, "search_many", lambda self, numbers: {HIT: DMM_VIDEO, MISS: None, BLOCKED: SourceBlocked})
    response = client.post("/api/search/dmm-batch", json={"numbers": [HIT, MISS, BLOCKED, FC2]})
    # FC2 不歸 DMM 管，不在結果裡
    assert response.json() == {"results": {
        HIT: {"status": "hit", "data": single}, MISS: {"status": "miss"}, BLOCKED: {"status": "unreachable"}}}
    assert dmm_requests == [] and app_sandbox.asked == []  # 不再逐部問 DMM，也不去問 JavBus


@pytest.mark.parametrize("dmm_param", ["miss", "unreachable"])
def test_stream_dmm_param_skips_dmm(app_sandbox, dmm_requests, stream_card, monkeypatch, dmm_param):
    monkeypatch.setattr(DMMScraper, "search", REAL_DMM_SEARCH)
    assert stream_card(dmm=dmm_param)["source"] == "javbus"
    assert dmm_requests == []
    stream_card()  # 下一次沒帶這個參數：照常問 DMM
    assert dmm_requests
