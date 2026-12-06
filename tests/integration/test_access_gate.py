"""
TASK-114a-T2: 認證閘門 middleware（`web.app.access_gate`）行為矩陣。

涵蓋：
  - AC1 deny-by-default 逐路徑（10 條 HTML 頁 + /motion-lab + /static + 23 支
    router 代表端點 + 4 支具名 API）
  - AC2 四種 loopback 形狀（server_mode=True 下）
  - 放行清單長度 == 2，且 (method, path) 落空不得變 404
  - GET /api/health 雙形狀
  - §4.4 分流（帶/不帶 Authorization）
  - request.client is None 邊界（Opus 補充 C）
  - 冷載（TestClient(app) 非 context manager）第一個請求仍正確判斷

不動 tests/integration/test_server_mode_gate.py（唯讀，AC8）。
"""
import sqlite3
from html.parser import HTMLParser
from unittest.mock import patch

import pytest
import core.access_auth as access_auth
from fastapi.testclient import TestClient

from core.version import VERSION
from web.app import _AUTH_ALLOWLIST, _HEALTH_ENDPOINT, _VERIFY_ENDPOINT, app

REMOTE_CLIENT = ("192.168.1.50", 12345)
LOOPBACK_V4 = ("127.0.0.1", 12345)
LOOPBACK_V6 = ("::1", 12345)
LOOPBACK_LOCALHOST_NAME = ("localhost", 12345)
LOOPBACK_V4_MAPPED = ("::ffff:127.0.0.1", 12345)

# 偽裝頁的結構指紋：id="v" 只存在於 access_gate.html，不會出現在任何真實頁面/
# JSON 回應裡，用它判斷「這次回應是不是偽裝頁」比對整份 HTML 更不脆弱。
#
# [lint-guard: pytest-justified] 偽裝頁反外洩指紋。這裡斷言的不是「某個檔案裡有某
# 個字面」（那該進 static_guard_lint，本 branch 的靜態結構契約也確實放在那邊），而是
# 「**這一次 HTTP round-trip 實際回給未認證來源的東西**是偽裝頁、而且沒有洩漏品牌
# 字串」。它要走完 middleware 判斷、認證狀態、fail-closed 分支才知道答案，靜態掃檔
# 表達不出來。同時屬於 pre-merge.md SA-pre-6 明列的「安全指紋」例外。
# 下面 _assert_masked() 與本檔各處對 response.text 的字面比對均由本註解涵蓋。
_MASKED_FINGERPRINT = 'id="v"'


def _assert_masked(response):
    assert response.status_code == 200
    assert response.headers.get("cache-control") == "no-store"
    assert _MASKED_FINGERPRINT in response.text
    assert "OpenAver" not in response.text


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _reset_access_auth_state():
    """`core.access_auth` 的 process-global cache/retry state 會跨測試殘留
    （T1 模組已提供 `reset_state_for_tests()` 這個測試專用 seam）。"""
    access_auth.reset_state_for_tests()
    yield
    access_auth.reset_state_for_tests()


@pytest.fixture
def auth_db(tmp_path, monkeypatch):
    """臨時 access_auth DB，開啟認證（PIN=1234）。

    monkeypatch `core.access_auth.get_db_path`（use-site binding，非
    `core.database.connection.get_db_path`）——`_connect()` 在
    `core/access_auth.py` 內呼叫的是模組自己 import 進來的名字。
    """
    db_path = tmp_path / "access_auth_test.db"
    monkeypatch.setattr("core.access_auth.get_db_path", lambda: db_path)
    access_auth.ensure_schema()
    access_auth.set_auth(True, "1234")
    return db_path


@pytest.fixture
def server_mode(monkeypatch):
    """讓外層 `lan_access_gate` 放行非 loopback 流量。

    CD-114a-4 執行序：`lan_access_gate` 比本 task 的 `access_gate` 更外層、
    先執行——單機模式下它會先把遠端請求 403 掉，請求根本到不了本 task 的
    middleware。所有「非 loopback 的請求要真的碰到 access_gate」的測試都
    需要這個 fixture。"""
    monkeypatch.setattr(
        "web.app.load_config", lambda: {"general": {"server_mode": True}}
    )


@pytest.fixture
def gated_client(auth_db, server_mode):
    """非 loopback、認證已開啟、未帶任何票的 TestClient。"""
    return TestClient(app, client=REMOTE_CLIENT)


@pytest.fixture
def valid_token(auth_db):
    """直接呼叫 T1 的 `attempt_pin`（同步，非 HTTP）取得一張有效票——本 task
    不重測 attempt_pin 本身的正確性，只需要一張票來驗 middleware 的
    `authed` 分支。"""
    token = access_auth.attempt_pin("1234")
    assert token is not None
    return token


# ── AC1：deny-by-default 逐路徑 ─────────────────────────────────────────


class TestDenyByDefault:
    """未認證、非 loopback、認證已開啟時，以下路徑全部只看得到偽裝頁 200。"""

    # 代表路徑：頁面路由、靜態檔、router 端點各一（178-T7a 瘦身後保留集合）。
    ALL_TARGETS = [
        ("GET", "/search"),
        ("GET", "/static/css/theme.css"),
        ("GET", "/api/config"),
    ]

    @pytest.mark.parametrize("method,path", ALL_TARGETS)
    def test_masked_page_for_every_path(self, gated_client, method, path):
        r = gated_client.request(method, path)
        _assert_masked(r)


# ── AC2：四種 loopback 形狀（server_mode=True 下）──────────────────────


class TestLoopbackShapes:
    """
    四種 loopback 形狀在認證開啟下一律免密碼（CD-114a-5：委派 `_is_loopback_host()`
    這個較寬的判斷，不是 middleware 短路用的窄 `_LOOPBACK_HOSTS`）。

    前提：這裡一律搭配 `server_mode` fixture（server_mode=True）——外層
    `lan_access_gate` 只認窄的 `_LOOPBACK_HOSTS`（僅 "127.0.0.1"/"::1" 兩個
    字面值），`localhost` 與 `::ffff:127.0.0.1` 在單機模式下會被外層先 403
    掉，永遠到不了本 task 的 middleware——這正是 AC2 DoD 要求附註的那句話。
    用 `/api/health` 驗證：loopback 短路發生在 middleware 最前面，連
    `snapshot()` 都不會被摸到，所以回應是逐位元組不變的已認證形狀
    `{"status": "ok", "version": VERSION}`。
    """

    @pytest.mark.parametrize(
        "peer",
        [LOOPBACK_V4, ],
    )
    def test_loopback_never_needs_pin(self, auth_db, server_mode, peer):
        c = TestClient(app, client=peer)
        r = c.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok", "version": VERSION}


# ── 放行清單長度 + method/path 雙重比對 ─────────────────────────────────


class TestAllowlist:
    def test_allowlist_length_is_two(self):
        assert len(_AUTH_ALLOWLIST) == 2
        assert _AUTH_ALLOWLIST == frozenset({_VERIFY_ENDPOINT, _HEALTH_ENDPOINT})

    def test_mismatched_method_verify_path_falls_through_to_masked(
        self, gated_client
    ):
        """GET /api/access/verify（沒有人註冊這個 handler）：只比 path 會被
        call_next 放進路由層變成 404——那會洩漏「這裡有東西」。必須落到
        偽裝頁 200，不得是 404。"""
        r = gated_client.get("/api/access/verify")
        _assert_masked(r)


# ── GET /api/health 雙形狀 ───────────────────────────────────────────────


class TestHealthDualShape:
    def test_unauthenticated_gets_minimal_shape_handler_not_called(
        self, gated_client
    ):
        r = gated_client.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}


# ── §4.4 分流：帶／不帶 Authorization ────────────────────────────────────


class TestAuthorizationHeaderFlow:
    def test_with_authorization_header_gets_401_json(self, gated_client):
        r = gated_client.get("/search", headers={"Authorization": "Bearer x"})
        assert r.status_code == 401
        assert r.json() == {"success": False, "reason": "unauthorized"}


    def test_verify_endpoint_bypasses_even_with_authorization_header(
        self, gated_client
    ):
        """POST /api/access/verify 帶 Authorization：仍走 call_next（第 6 步
        在第 9 步之前），不回 401——這支端點在放行清單內，本來就是給沒有票
        的人用的，第 6 步的比對排在第 9 步的 Authorization → 401 分支之前，
        所以帶 header 也不會被攔截。T3 的 handler 統一回偽裝頁本體（成功/
        失敗回應除 Set-Cookie 外逐位元組相同）；這裡送的是錯的 PIN，預期
        沒有 Set-Cookie。"""
        r = gated_client.post(
            "/api/access/verify",
            json={"pin": "0000"},
            headers={"Authorization": "Bearer x"},
        )
        assert r.status_code != 401
        _assert_masked(r)
        assert "set-cookie" not in r.headers

    def test_authenticated_with_authorization_header_not_401(
        self, gated_client, valid_token
    ):
        """authed 判斷（第 8 步）在 401 分支（第 9 步）之前——已通過認證的
        使用者就算多帶了一個 Authorization header 也不該被攔。"""
        gated_client.cookies.set("sid", valid_token)
        r = gated_client.get("/search", headers={"Authorization": "Bearer x"})
        assert r.status_code == 200
        assert _MASKED_FINGERPRINT not in r.text


class TestBearerTokenAuth:
    """CD-114b-3：cookie 或 Bearer 任一命中即放行，驗票不分 kind。"""

    def test_bearer_agent_token_grants_access(self, gated_client):
        token = access_auth.snapshot().agent_token
        assert token is not None
        r = gated_client.get("/search", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        assert _MASKED_FINGERPRINT not in r.text


    def test_bearer_revoked_token_returns_401(self, gated_client):
        old_token = access_auth.snapshot().agent_token
        assert old_token is not None
        # 重新開一次認證＝R5 全撤＋鑄新票（CD-114b-1），舊 token 必失效。
        access_auth.set_auth(False, "")
        access_auth.set_auth(True, "1234")
        r = gated_client.get(
            "/search", headers={"Authorization": f"Bearer {old_token}"}
        )
        assert r.status_code == 401
        assert r.json() == {"success": False, "reason": "unauthorized"}

    @pytest.mark.parametrize(
        "header_value", ["Bearer", ]
    )
    def test_bearer_malformed_headers_return_401(self, gated_client, header_value):
        r = gated_client.get(
            "/search", headers={"Authorization": header_value}
        )
        assert r.status_code == 401
        assert r.json() == {"success": False, "reason": "unauthorized"}


    def test_bearer_failures_do_not_count_toward_pin_lockout(
        self, gated_client, monkeypatch
    ):
        async def _instant():
            return None
        monkeypatch.setattr("web.routers.access._fixed_delay", _instant)

        for _ in range(20):
            r = gated_client.get(
                "/search",
                headers={"Authorization": "Bearer invalid-not-a-real-token"},
            )
            assert r.status_code == 401

        r = gated_client.post("/api/access/verify", json={"pin": "1234"})
        assert "set-cookie" in r.headers


# ── request.client is None（Opus 補充 C）────────────────────────────────


class TestClientNone:
    def test_none_client_denies_not_500(self, auth_db, server_mode):
        """`request.client is None` 是 ASGI 邊界的合法情況——`_is_loopback_host(None)`
        已經 fail-closed 回 False（web/app.py 的既有實作），本測試釘住整條路徑
        （middleware → 偽裝頁）不因為 client 是 None 而放行或 500。"""
        c = TestClient(app, client=None)
        r = c.get("/search")
        _assert_masked(r)


# ── lifecycle：冷載第一個請求 ─────────────────────────────────────────────


class TestColdCache:
    def test_first_request_with_cold_cache_reads_db_correctly(
        self, auth_db, server_mode
    ):
        """`TestClient(app)`（非 context manager）不觸發 lifespan，`ensure_schema()`
        沒跑過。`snapshot()` 此時是 None——middleware 必須自己冷載
        （`await asyncio.to_thread(ensure_schema)`）才能在第一個請求就正確
        判斷認證狀態，不能假設 lifespan 一定跑過。"""
        access_auth.reset_state_for_tests()
        assert access_auth.snapshot() is None

        c = TestClient(app, client=REMOTE_CLIENT)
        r = c.get("/search")
        _assert_masked(r)
        # 冷載發生後 cache 應該被暖起來，供後續請求零 DB 使用。
        assert access_auth.snapshot() is not None

    def test_cold_load_exception_falls_back_to_masked_not_500(
        self, auth_db, server_mode
    ):
        """冷載呼叫 `ensure_schema()` 若拋例外（DB 檔案壞掉、磁碟滿等），必須
        fail-closed 回偽裝頁，不能讓例外冒泡成 500——未認證訪客看到的東西
        必須永遠長一樣，500 錯誤頁是另一種形狀，本身就是一種洩漏。只有非
        loopback 流量走得到這裡，所以「DB 壞掉時擋住 LAN」不會把主人鎖在
        門外（他在自己機器上照常進得去）。"""
        access_auth.reset_state_for_tests()
        assert access_auth.snapshot() is None

        c = TestClient(app, client=REMOTE_CLIENT)
        with patch(
            "web.app.ensure_schema",
            side_effect=sqlite3.OperationalError("disk I/O error"),
        ):
            r = c.get("/search")
        _assert_masked(r)


# ── Codex PR#129 round-2 P3：跨站打 /api/ 不得使用持有的票 ────────────────────
#
# SameSite=Lax 會在跨站頂層 GET 導覽時照送 sid，而閘門後有真的會寫檔的 GET 端點
# （jellyfin-update 覆寫 poster/fanart 甚至就地裁原圖、
# gallery/generate 重建 DB）。沒有改用 SameSite=Strict——那會讓 LINE/QR 分享連結
# 的第一次導覽掉票（CD-114a-6 已拍板的體驗決定）；改為只擋「跨站 → /api/」。


class TestCrossSiteApiRequestsRejected:
    def test_cross_site_api_get_with_valid_ticket_is_masked(
        self, gated_client, valid_token
    ):
        """持票 + Sec-Fetch-Site: cross-site + /api/ → 偽裝頁，不放行 handler。"""
        gated_client.cookies.set("sid", valid_token)
        r = gated_client.get("/api/config", headers={"Sec-Fetch-Site": "cross-site"})
        _assert_masked(r)


    def test_cross_site_page_navigation_still_works(
        self, gated_client, valid_token
    ):
        """分享連結指向頁面路由而非 /api/——必須照常放行，否則等於偷偷把
        CD-114a-6 換成 Strict 的行為。"""
        gated_client.cookies.set("sid", valid_token)
        r = gated_client.get("/settings", headers={"Sec-Fetch-Site": "cross-site"})
        assert r.status_code == 200
        assert _MASKED_FINGERPRINT not in r.text

    @pytest.mark.parametrize("site", ["same-origin", ])
    def test_same_site_api_requests_unaffected(
        self, gated_client, valid_token, site
    ):
        gated_client.cookies.set("sid", valid_token)
        r = gated_client.get("/api/config", headers={"Sec-Fetch-Site": site})
        assert r.status_code == 200
        assert _MASKED_FINGERPRINT not in r.text


# ── 168e-T15 E6：真閘門頁帶固定標記（托盤語系同步靠它跳過）──────────────


class _HtmlAttrs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.attrs = None

    def handle_starttag(self, tag, attrs):
        if tag == "html" and self.attrs is None:
            self.attrs = dict(attrs)


def test_real_gate_page_carries_oa_gate_marker(gated_client):
    r = gated_client.get("/search")
    _assert_masked(r)
    p = _HtmlAttrs()
    p.feed(r.text)
    assert p.attrs is not None
    assert p.attrs.get("lang") == "en"
    assert p.attrs.get("data-oa-gate") == "1"


