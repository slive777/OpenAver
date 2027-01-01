"""CF 驗證相關端點：/api/cf/status、/api/cf/abandon、重刮預覽與搜尋遇到 CF 時的回應。

換掉的只有 CF transport（`register_cf_transport`，沒有桌面殼時本來就要有人註冊），爬蟲照真的跑。
"""
import pytest

from core.cf_transport import (
    CfChallengeRequired, CfTransportUnavailable, get_cf_transport, register_cf_transport,
)
from core.scrapers.fc2_javten import JAVTEN_ORIGIN
from core.scrapers.javlibrary import JAVLIBRARY_ORIGIN


class Window:
    """假的驗證視窗：`ready`／`fetch` 給例外就拋。"""

    def __init__(self, ready=True, fetch=None):
        self.ready, self.fetched, self.solving = ready, fetch, []

    def is_ready(self, _key):
        if isinstance(self.ready, Exception):
            raise self.ready
        return self.ready

    def fetch(self, *_args, **_kwargs):
        raise self.fetched

    def begin_solve(self, origin, key):
        self.solving.append((origin, key))


@pytest.fixture
def transport():
    previous = get_cf_transport()

    def use(**kwargs):
        window = Window(**kwargs)
        register_cf_transport(window)
        return window

    yield use
    register_cf_transport(previous)


@pytest.mark.parametrize("ready, want", [
    (True, {"ready": True}),
    # 視窗死了（關掉）要跟「還沒解完」分得開，前端才停止輪詢
    (CfTransportUnavailable("window destroyed"), {"ready": False, "unavailable": True}),
], ids=["就緒", "視窗死了"])
def test_status(client, transport, ready, want):
    transport(ready=ready)
    assert client.get("/api/cf/status").json() == want


@pytest.fixture
def lost_shell(monkeypatch):
    import time

    from core import cf_handoff
    from web.routers import notifications

    notifications._notifications.clear()
    broker = cf_handoff.Broker()
    monkeypatch.setattr(cf_handoff, "_broker", broker)
    prev = get_cf_transport()
    register_cf_transport(cf_handoff.transport())
    tok = cf_handoff.current_key.set(cf_handoff._UNSET)
    broker.register_shell("loopback", ["javlibrary"])
    # 殼過期（> LIVENESS_S 沒再回報）→ is_ready 立即失敗並記下 shell_lost
    monkeypatch.setattr(cf_handoff, "_now", lambda: time.monotonic() + cf_handoff.LIVENESS_S + 100)
    yield broker
    cf_handoff.current_key.reset(tok)
    register_cf_transport(prev)
    notifications._notifications.clear()


def last_notice(client):
    item, = client.get("/api/notifications").json()["items"]
    return item["level"], item["title_key"], item["task_type"]


def test_abandon_after_shell_lost_says_reopen(client, lost_shell):
    """TASK-168d-T2：這台殼剛失聯 → 通知叫使用者重開殼，不是說他沒點驗證。"""
    assert client.get("/api/cf/status", params={"key": "javlibrary"}).json() == {"ready": False, "unavailable": True}
    client.post("/api/cf/abandon")
    assert last_notice(client) == ("warn", "notif.cf_shell_lost", "cf_abandon")


def test_abandon_without_any_loss_keeps_timeout_text(client, lost_shell):
    client.post("/api/cf/abandon", params={"key": "fc-javten"})
    assert last_notice(client)[1] == "notif.jl_cf_timeout"


def preview(client, source="javlibrary"):
    number = "FC2-PPV-1234567" if source == "fc-javten" else "SONE-205"
    response = client.post("/api/rescrape/preview", json={"number": number, "source": source})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("source, origin", [("javlibrary", JAVLIBRARY_ORIGIN), ("fc-javten", JAVTEN_ORIGIN)])
def test_preview_challenge_opens_the_window_for_that_site(client, transport, app_sandbox, source, origin):
    window = transport(fetch=CfChallengeRequired("CF challenge"))

    def blocked(_number):  # javten 不經視窗抓頁面，它自己回報要驗證
        raise CfChallengeRequired("CF challenge")

    if source == "fc-javten":
        app_sandbox.sources(**{"fc-javten": blocked})

    data = preview(client, source)

    assert (data["success"], data["cf_needed"]) == (False, True)
    if source == "fc-javten":
        assert data["cf_source"] == "fc-javten"
    assert window.solving == [(origin, source)]


def test_preview_without_window_says_unavailable(client, transport):
    window = transport(fetch=CfTransportUnavailable("no transport"))

    data = preview(client)

    assert (data["success"], data["cf_unavailable"]) == (False, True)
    assert window.solving == []


def test_search_challenge_is_a_sentence_not_500(client, transport):
    transport(fetch=CfChallengeRequired("CF challenge"))
    response = client.get("/api/search", params={"q": "TCD-332", "mode": "exact", "source": "javlibrary"})
    assert response.status_code == 200
    data = response.json()
    assert (data["success"], data["data"], data["total"]) == (False, [], 0)
    assert "CF" in data["error"]
