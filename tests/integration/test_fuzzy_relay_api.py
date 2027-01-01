"""test_fuzzy_relay_api.py — 路由接上片商搜尋（175b-T9）。

走真的路由、smart_search 與接力；JavBus 的片商清單換在 provider 的 run_maker（回我們自己的結果物件），
片商名單靠暫存庫裡的片。不連外、不碰真實片庫。
"""
import datetime

import pytest

from core.database import Video, VideoRepository
from core.path_utils import to_file_uri
from core.search_providers.javbus import JavBusProvider
from core.search_providers.types import MakerSearchResult

LIMIT = 20


@pytest.fixture
def short_maker_page(app_sandbox, monkeypatch):
    """片庫有一部 SOD 的片；片商清單這頁有 1 部詳情失敗只剩 19 張、來源說還有下一頁。"""
    def run_maker(self, *args, **kwargs):
        cards = [{"number": f"SOD-{i:03d}", "title": f"t{i}", "actors": []} for i in range(LIMIT - 1)]
        return MakerSearchResult(cards, True, None)

    monkeypatch.setattr(JavBusProvider, "run_maker", run_maker)
    app_sandbox.sources(javbus=None)
    _own(app_sandbox, "SOD")


def _own(app_sandbox, maker):
    VideoRepository(app_sandbox.db_path).upsert_batch([Video(
        path=to_file_uri(str(app_sandbox.media / f"{maker}.mp4"), {}), number=f"{maker}-001", title="t",
        maker=maker, size_bytes=1, mtime=1.0)])


def test_rest_typed_maker_uses_provider_has_more_when_page_is_short(client, short_maker_page):
    """打片商名 → 走片商清單；少一張「載入更多」也不能消失"""
    body = client.get("/api/search", params={"q": "SOD", "limit": LIMIT}).json()
    assert body["mode"] == "maker" and body["total"] == LIMIT - 1 and body["has_more"] is True


def test_stream_typed_maker_uses_provider_has_more_when_page_is_short(client, parse_sse_events, short_maker_page):
    events = parse_sse_events(client.get("/api/search/stream", params={"q": "SOD", "limit": LIMIT}).text)
    assert events[0] == {"type": "mode", "mode": "maker"}
    result = next(e for e in events if e.get("type") == "result")
    assert result["total"] == LIMIT - 1 and result["has_more"] is True


def test_stream_full_number_stays_exact_even_if_prefix_is_a_known_maker(client, parse_sse_events, app_sandbox):
    """R21：完整番號先判 exact，不被片商名單改判"""
    app_sandbox.sources(javbus=None)
    _own(app_sandbox, "SSIS")
    events = parse_sse_events(client.get("/api/search/stream", params={"q": "SSIS-816", "limit": LIMIT}).text)
    assert events[0]["mode"] == "exact"


# ---------------------------------------------------------------- 175c-T9：只開 DMM 時的片商膠囊列
#
# DMM 實際回答片商搜尋（REST／SSE／膠囊別名）的端到端不在這裡造假回應：靠活站金絲雀
# （tests/smoke/test_dmm_search_canary.py）。這裡只留不碰站方回應的一案：鏈只有 dmm 時膠囊列啟用。
def test_capsules_enabled_when_only_dmm_is_on(client, app_sandbox, monkeypatch):
    """使用者只開 DMM 進搜尋頁 → 片商膠囊列可用（DMM 宣告了 MAKER）；DMM 也關了 → 整排停用。"""
    monkeypatch.setattr("web.routers.search._today", lambda: datetime.date(2026, 10, 21))
    app_sandbox.enable_sources("dmm")
    body = client.get("/api/search/maker-capsules").json()
    assert body["success"] is True and body["maker_search_enabled"] is True
    assert body["hidden_keys"] == []  # 鏈不是恰為 javbus ⇒ 不信 JavBus 的「沒有這家」對照表
    app_sandbox.enable_sources()
    body = client.get("/api/search/maker-capsules").json()
    assert body["success"] is True and body["maker_search_enabled"] is False
