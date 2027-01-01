"""搜尋 API：從端點打進去，看回應、看真的送出去的請求。來源與圖床都換成我們自己的回答，不連外。"""

import asyncio
import logging
import threading
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

import pytest
import requests
from _app_sandbox import jpeg
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient

from core import auto_organize_state
from core.metatube.state import metatube_state
from core.scrapers import JavBusScraper
from core.scrapers.models import Video
from web.app import app

pytestmark = pytest.mark.usefixtures("empty_library_makers")


def found(number):
    return Video(number=number, title=f"Title {number}", source="javbus", cover_url="https://img.example/c.jpg")


@pytest.fixture
def javbus_list(no_entity_lookup, app_sandbox, monkeypatch):
    """只開 JavBus：`javbus_list(番號...)` 之後，前綴與女優名搜尋都列出這幾部。"""
    app_sandbox.sources(javbus=found)

    def install(*numbers):
        monkeypatch.setattr(JavBusScraper, "get_ids_from_search", lambda self, *a, page=1, **k: list(numbers) if page == 1 else [])
    return install


# ============ 參數驗證、來源清單 ============

class TestSearchSourceValidation:
    """source 參數驗證（TASK-61a-4、TASK-135-T7）。mode=exact 指定來源查得到見 test_advanced_search.py"""

    @pytest.mark.parametrize("params,error", [
        ({"source": "nope"}, "未知來源: nope"),
        ({"source": "dmm", "mode": "auto"}, "source 僅在 mode=exact 時生效，請改用 mode=exact 或移除 source"),
    ])
    def test_bad_source_returns_400(self, client, params, error):
        response = client.get('/api/search', params={'q': 'SONE-103', **params})
        assert response.status_code == 400
        assert response.json() == {"success": False, "error": error}


class TestSearchSources:
    """搜尋來源 API 測試"""

    def test_get_sources(self, client):
        """預設設定：有「自動」與各家，每家有 id、name；order 不含只能手動選的（D7 守衛）"""
        data = client.get("/api/search/sources").json()
        assert len(data["sources"]) >= 2 and all("id" in s and "name" in s for s in data["sources"])
        assert "auto" in [s["id"] for s in data["sources"]]
        assert "javlibrary" not in data["order"]
        assert not any(s.startswith("metatube:") for s in data["order"])

    def test_sources_order_full_set_under_partial_config(self, client, app_sandbox):
        """partial-builtin config（只含 3 row）下 order 仍回全 8 builtin（Codex P1 守衛）

        _is_valid_sources 把 partial sources 段視為合法 idempotent、不補齊；route
        不得因此縮小 ⟳ 可切換集合。order 應 backfill 至全 8 個 builtin 且 ⊆ sources。
        """
        from core.scrapers.utils import SOURCE_ORDER
        app_sandbox.write_config(sources=[
            {'id': 'javbus', 'type': 'builtin', 'enabled': True, 'order': 1},
            {'id': 'dmm', 'type': 'builtin', 'enabled': True, 'order': 0},
            {'id': 'javdb', 'type': 'builtin', 'enabled': True, 'order': 2}])
        data = client.get("/api/search/sources").json()
        assert set(data["order"]) == set(SOURCE_ORDER)
        assert data["order"][:3] == ['dmm', 'javbus', 'javdb']  # 前 3 依 config order
        assert set(data["order"]) <= {s["id"] for s in data["sources"]}


# ============ SSE Stream 協議測試 ============

class TestSearchStreamSSE:
    """測試 /api/search/stream SSE 協議行為"""

    @pytest.fixture
    def stream(self, client, parse_sse_events):
        def ask(q):
            events = parse_sse_events(client.get('/api/search/stream', params={'q': q}).text)
            kinds = [e['type'] for e in events]
            assert kinds.count('result') == 1
            return events, kinds, events[kinds.index('result')]
        return ask

    def test_exact_mode_sends_result_event(self, app_sandbox, stream):
        """exact 番號搜尋應送傳統 result event，不受 seed/result-item 影響（C8）"""
        app_sandbox.sources(javbus=found)
        _, kinds, result = stream('SSIS-816')
        assert result['success'] is True and result['total'] == 1
        assert [card['number'] for card in result['data']] == ['SSIS-816']
        assert not {'seed', 'result-item', 'result-complete'} & set(kinds)

    def test_actress_mode_sends_result_and_ordering(self, javbus_list, stream):
        """actress 模式下 SSE 應送出 result event，且 result-complete 在 result 之前"""
        javbus_list('SONE-100', 'SONE-101', 'SONE-102')
        _, kinds, result = stream('三上悠亜')
        assert result['success'] is True and result['mode'] == 'actress' and result['total'] == 3
        assert {card['number'] for card in result['data']} == {'SONE-100', 'SONE-101', 'SONE-102'}
        assert kinds.index('result-complete') < kinds.index('result')

    def test_double_seed_protection(self, app_sandbox, javbus_list, stream):
        """前綴列得出番號、詳情全失敗 → 退到女優名搜尋才拿到：只能有一個 seed，結果是退路那份"""
        javbus_list('SONE-100', 'SONE-101')
        app_sandbox.sources(javbus=lambda number: found(number) if app_sandbox.asked.count(("javbus", number)) > 1 else None)
        events, kinds, result = stream('SONE')
        assert kinds.count('seed') == kinds.count('result-complete') == 1
        assert set(events[kinds.index('seed')]['slots']) == {'SONE-100', 'SONE-101'}
        assert result['success'] is True and result['total'] == 2


# ============ 檔案清單 ============

@pytest.mark.parametrize("name,kept", [("test.strm", True), ("small.mp4", False)])
def test_filter_files_drops_small_videos_but_not_strm(client, app_sandbox, name, kept):
    """.strm 本來就只有幾十個位元組，不能被「最小檔案大小」濾掉"""
    app_sandbox.write_config(scraper={"video_extensions": [".mp4", ".strm"]}, gallery={"min_size_mb": 1})
    film = app_sandbox.film(app_sandbox.media / name, size=100)
    data = client.post("/api/search/filter-files", json={"paths": [str(film)]}).json()
    assert [f["path"] for f in data["files"]] == [str(film)] * kept
    assert data["rejected"]["size"] == (not kept)


class TestFavoriteFiles:
    """Test /api/search/favorite-files"""

    def test_favorite_files_unset_non_desktop_returns_error_without_scanning_cwd(self, client, app_sandbox, monkeypatch):
        monkeypatch.delenv("OPENAVER_STANDALONE", raising=False)
        app_sandbox.write_config(search={"favorite_folder": ""})
        monkeypatch.chdir(app_sandbox.film(app_sandbox.media / "cwd.mp4").parent)
        assert client.get("/api/search/favorite-files").json() == {
            "success": False, "error": "favorite_folder_unset", "folder": ""}

    def test_get_favorite_files_success(self, client, app_sandbox):
        """只列夠大的影片"""
        film = app_sandbox.film(app_sandbox.media / "fav" / "test_fav.mp4", size=1024 * 1024 + 1)
        film.with_name("test.txt").write_bytes(b"hello")
        app_sandbox.write_config(scraper={"video_extensions": [".mp4"]}, gallery={"min_size_mb": 1},
                                 search={"favorite_folder": str(film.parent)})
        data = client.get("/api/search/favorite-files").json()
        assert data["success"] is True and data["files"] == [str(film)]


# ============ /api/proxy-image ============

class ImageHost:
    """圖床接點（`HTTPAdapter.send`）。`sent`＝真的送出去的（請求, 代理）；`reply`＝(狀態碼, 標頭, 內容) 或例外。"""

    def __init__(self, monkeypatch):
        self.sent, self.reply = [], (200, {}, jpeg())
        monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", lambda _adapter, request, **kwargs: self._send(request, **kwargs))

    def _send(self, request, proxies=None, **_kwargs):
        self.sent.append((request, proxies))
        if isinstance(self.reply, Exception):
            raise self.reply
        response = requests.Response()
        response.url, response.request = request.url, request
        response.status_code, headers, response._content = self.reply
        response._content_consumed = True
        response.headers.update(headers)
        return response


class TestProxyImage:
    """Referer 與 SSRF（167 公網規則會解析 host；預設回公網，個別格自己覆寫成私網）"""

    @pytest.fixture(autouse=True)
    def _setup(self, client, public_resolver, monkeypatch):
        self.resolve = public_resolver()
        self.host = ImageHost(monkeypatch)
        self.get = lambda url: client.get('/api/proxy-image', params={'url': url})

    @pytest.fixture
    def metatube(self):
        metatube_state.connect('http://127.0.0.1:8900', '', [])
        yield
        metatube_state.disconnect()

    @pytest.mark.parametrize("url,referer", [
        ('https://awsimgsrc.dmm.co.jp/pics_dig/mono/movie/adult/sone103/sone103jp-1.jpg', 'https://www.dmm.co.jp/'),
        ('https://www.javbus.com/pics/cover/abc.jpg', 'https://www.javbus.com/'),
        ('https://cdn.example.com/image.jpg', ''),  # 名單外的公網 domain 照常代理（167）
    ])
    def test_public_image_is_fetched_once_with_the_right_referer(self, url, referer):
        assert self.get(url).status_code == 200
        [(request, _)] = self.host.sent
        assert (request.url, request.headers['Referer']) == (url, referer)
        assert self.resolve.calls

    @pytest.mark.parametrize("url", [
        'http://192.168.1.1/admin', 'http://127.0.0.1/',
        'http://169.254.169.254/latest/meta-data/',  # 雲端主機的內部資訊
    ])
    def test_ssrf_private_target_blocked(self, url):
        assert self.get(url).status_code == 403
        assert self.host.sent == []

    def test_ssrf_redirect_not_followed(self, caplog):
        """白名單內 host 回 302 指向內網 → 不跟過去、回非 200；log 只記兩邊 host，不記完整 Location"""
        self.host.reply = (302, {'Location': 'http://127.0.0.1/evil'}, b'')
        with caplog.at_level(logging.WARNING):
            assert self.get('https://pics.dmm.co.jp/mono/movie/adult/sone103/sone103pl.jpg').status_code != 200
        assert len(self.host.sent) == 1
        assert any(all(word in r.getMessage() for word in ('pics.dmm.co.jp', '302', '127.0.0.1')) for r in caplog.records)
        assert 'http://127.0.0.1/evil' not in caplog.text

    def test_ssrf_403_logs_host_without_query(self, caplog, public_resolver):
        """解析成私網 → 403；log 記 host 與原因，不洩漏 query 中的 token"""
        resolve = public_resolver({'evil.com': ['10.0.0.5']})
        with caplog.at_level(logging.WARNING):
            assert self.get('https://evil.com/image.jpg?token=secret123').status_code == 403
        assert self.host.sent == [] and 'evil.com' in resolve.calls
        assert any('evil.com' in r.getMessage() and '非公網目標' in r.getMessage() for r in caplog.records)
        assert 'secret123' not in caplog.text

    @pytest.mark.parametrize("address,status,proxies", [
        ('10.0.0.5', 403, []),  # 站方把圖片 host 指到內網：設了 proxy 也照擋（167-T3 I1b）
        ('8.8.8.8', 200, ['http://p:1']),
    ])
    def test_public_check_still_applies_with_proxy(self, app_sandbox, public_resolver, address, status, proxies):
        app_sandbox.write_config(search={"proxy_url": "http://p:1", "proxy_scope": "all"})
        resolve = public_resolver({'cdn.example.com': [address]})
        assert self.get('https://cdn.example.com/c.jpg').status_code == status
        assert [used['https'] for _, used in self.host.sent] == proxies
        assert 'cdn.example.com' in resolve.calls

    def test_proxy_image_exception_log_does_not_leak_query_or_userinfo(self, caplog):
        """圖片 URL 常帶簽名／token：抓圖出錯時 log 只記 host 與 path（Codex PR review P1 的相鄰洩漏點）"""
        self.host.reply = RuntimeError('boom')
        with caplog.at_level(logging.ERROR):
            assert self.get('https://pics.dmm.co.jp/mono/movie/x/xpl.jpg?token=secret123&sig=abc').status_code == 404
        assert 'secret123' not in caplog.text and 'sig=abc' not in caplog.text
        assert 'pics.dmm.co.jp' in caplog.text and '/mono/movie/x/xpl.jpg' in caplog.text

    # ---- TASK-113c-T3a：連著 metatube（127.0.0.1:8900）時，只放行它的 /v1/images/ ----
    #
    # path 閘門是**正向字元允許清單**，不是列舉違規編碼：列舉 `%2e`/`%2f` 那一版被五種寫法打穿
    # （雙重編碼、overlong UTF-8 ×2、matrix parameter、NUL），每種都實測回 200 並原樣送出去
    # （CD-113c-11「無法判定一律 fail-closed」）。
    # `?url=`：metatube 會**自己去抓**那個目標，外層白名單看不到那一層。它綁 loopback、OpenAver 開區網時，
    # 區網客戶端能透過我們構到只有本機構得到的服務，所以必須在**發出請求之前**就拒絕（Codex PR#128 round-2 P3）。
    @pytest.mark.parametrize("url", [
        'http://127.0.0.1:8900/v1/images/../db',
        'http://127.0.0.1:8900/v1/db/version',              # 不是圖片路徑
        'http://127.0.0.1:6379/v1/images/primary/x/y',      # 同 host 別的埠（裁決 1）
        'http://127.0.0.1:8900/v1/images/%252e%252e/db',    # 雙重百分比編碼
        'http://127.0.0.1:8900/v1/images/..;/db',           # matrix parameter（Tomcat 類）
        'http://127.0.0.1:8900/v1/images//x',               # 空段
        *(f'http://127.0.0.1:8900/v1/images/primary/FANZA/ssis-001?url={quote(nested, safe="")}&ratio=0&quality=100'
          for nested in ('http://127.0.0.1:6379/', 'http://nas/photo.jpg')),  # 同機 Redis、裸內網名
    ])
    def test_metatube_other_targets_blocked(self, metatube, url):
        assert self.get(url).status_code == 403
        assert self.host.sent == []

    @pytest.mark.parametrize("path", [
        'primary/x/y', 'backdrop/P_v2/abc_123.jpg',
        # 實跑 metatube 產出的真實圖床 URL：巢狀目標是公開圖床就要放行，不然破圖修復等於沒做
        f'primary/TOKYO-HOT/n1749?url={quote("https://my.cdn.tokyo-hot.com/media/n1749/jacket/n1749.jpg", safe="")}&ratio=0&quality=100',
    ])
    def test_metatube_real_image_paths_allowed(self, metatube, path):
        """正向對照：沒有這一組，上面那組「全部 403」用一個 `return False` 就能造假。"""
        assert self.get(f'http://127.0.0.1:8900/v1/images/{path}').status_code == 200
        assert len(self.host.sent) == 1


# ============ since、discovery、POST /api/batch-search ============

@pytest.mark.parametrize("released,kept", [("2025-12-31", False), ("2026-01-15", True)])
def test_since_filters_old_results(client, app_sandbox, released, kept):
    """since=2026-01-01 應過濾 date < 2026-01-01 的結果"""
    app_sandbox.sources(javbus=lambda number: Video(number=number, title="T", date=released, source="javbus"))
    data = client.get('/api/search', params={'q': 'SONE-100', 'since': '2026-01-01'}).json()
    assert data['success'] is kept
    assert [card['number'] for card in data['data']] == ['SONE-100'] * kept


def test_discovery_true_sets_flag_in_response(client, javbus_list):
    """discovery=true 時回傳包含 discovery: true"""
    javbus_list('SONE-100')
    data = client.get('/api/search', params={'q': '三上悠亜', 'mode': 'actress', 'discovery': 'true'}).json()
    assert data['discovery'] is True
    assert [card['number'] for card in data['data']] == ['SONE-100']


@pytest.mark.parametrize("extra,has_cover", [({}, True), ({'include_covers': False}, False)])
def test_batch_search_found_not_found_and_covers(client, app_sandbox, extra, has_cover):
    """1 found + 1 not found → results + summary 正確；include_covers=false 不帶封面網址（預設帶）"""
    app_sandbox.sources(javbus=lambda number: found(number) if number == 'SONE-205' else None)
    data = client.post('/api/batch-search', json={'numbers': ['SONE-205', 'FAKE-999'], **extra}).json()
    hit = data['results']['SONE-205']
    assert hit['found'] is True and hit['title'] == 'Title SONE-205'
    assert ('cover' in hit) is has_cover
    assert data['results']['FAKE-999']['found'] is False
    assert data['summary'] == {'total': 2, 'found': 1, 'not_found': 1}


# ============ 定時整理讓路 ============

@pytest.fixture
def no_organize_round():
    """前後都回到「沒有一輪在跑、使用者最近沒動過」（本檔其他測試打端點會留下「剛剛動過」）。"""
    def reset():
        auto_organize_state.exit_cron()
        auto_organize_state.mark_manual_activity(now=float("-inf"))
    reset()
    yield
    reset()


@pytest.mark.parametrize("user_action,stops_round", [
    (lambda client: client.get("/api/search/favorite-files"), True),
    (lambda client: client.get("/api/search/stream?q=ABC-123"), False),
    (lambda client: client.post("/api/scrape-single", json={"file_path": "/nonexistent/test.mp4", "number": "ABC-123"}), False),
], ids=["favorite_files", "search", "scrape_single"])
def test_scheduled_round_gives_way_to_user(client, app_sandbox, no_organize_round, user_action, stops_round):
    """DoD-6：使用者一動，下一輪排程先不開始；只有打開「我的最愛」會叫停正在跑的那一輪。"""
    app_sandbox.sources(javbus=None)
    assert auto_organize_state.enter_cron("schedule") is True
    user_action(client)
    assert auto_organize_state.should_abort() is stops_round
    auto_organize_state.exit_cron()
    assert auto_organize_state.enter_cron("schedule") is False


# ============ TASK-144-T5：auto-organize 三端點 ＋ lifespan ============

@pytest.mark.usefixtures("no_organize_round")
class TestAutoOrganizeEndpoints:
    """TASK-144-T5：config / use-resolved-folder / run-now 與 lifespan 接線。"""

    def test_auto_organize_config_requires_favorite_folder(self, client):
        """DoD-12：favorite_folder 空時只允許寫 False。"""
        from core import config as core_config
        core_config.mutate_config(
            lambda cfg: cfg.setdefault("search", {}).update({"favorite_folder": ""})
        )

        resp = client.post("/api/search/auto-organize/config", json={"enabled": True})
        assert resp.status_code == 200
        assert resp.json() == {"success": False, "error": "favorite_folder_unset"}

        resp_off = client.post("/api/search/auto-organize/config", json={"enabled": False})
        assert resp_off.status_code == 200
        assert resp_off.json() == {"success": True}


    def test_disabling_toggle_aborts_running_round(self, client):
        """Codex PR#181 之後的最壞情況盤點 R1：撥掉開關＝叫停正在跑的那一輪。

        使用者流程：打開「定時整理」面板 → 看到「目前正在執行一輪」、覺得不對勁把開關
        撥掉 → 修正前那一輪**繼續搬檔改名到跑完為止**（最愛資料夾 1965 個檔的第一輪是
        數小時等級）。面板上沒有停止鈕，`request_abort()` 全庫唯一的呼叫點是「我的最愛」
        按鈕，所以使用者唯一的脫身方式是關掉整個 App。
        """
        from core import config as core_config

        core_config.mutate_config(
            lambda cfg: cfg.setdefault("search", {}).update(
                {"favorite_folder": "/tmp/fav-for-ao"}
            )
        )

        assert auto_organize_state.enter_cron("run_now") is True
        try:
            assert auto_organize_state.should_abort() is False

            resp = client.post("/api/search/auto-organize/config", json={"enabled": False})
            assert resp.status_code == 200
            assert resp.json() == {"success": True}
            assert auto_organize_state.should_abort() is True, (
                "撥掉開關之後那一輪還在搬檔改名，而畫面上沒有任何其他停止入口"
            )
        finally:
            auto_organize_state.exit_cron()

    def test_enabling_toggle_does_not_abort(self, client):
        """反向鎖：撥「開」不得設中止旗標（否則剛開的排程立刻自廢）。"""
        from core import config as core_config

        core_config.mutate_config(
            lambda cfg: cfg.setdefault("search", {}).update(
                {"favorite_folder": "/tmp/fav-for-ao"}
            )
        )

        assert auto_organize_state.enter_cron("run_now") is True
        try:
            resp = client.post("/api/search/auto-organize/config", json={"enabled": True})
            assert resp.status_code == 200
            assert auto_organize_state.should_abort() is False
        finally:
            auto_organize_state.exit_cron()


    # [lint-guard: pytest-justified] 模板 x-show 與 autoOrganizePanel() 欄位名的跨檔 Alpine state 契約＋i18n 文字

    def test_use_resolved_folder_unset_non_desktop_returns_error_and_does_not_write_config(
        self, client, monkeypatch
    ):
        from core import config as core_config

        monkeypatch.delenv("OPENAVER_STANDALONE", raising=False)
        core_config.mutate_config(
            lambda cfg: cfg.setdefault("search", {}).update({"favorite_folder": ""})
        )
        before = core_config.CONFIG_PATH.read_bytes()

        response = client.post("/api/search/auto-organize/use-resolved-folder")

        assert response.status_code == 200
        assert response.json() == {"success": False, "error": "favorite_folder_unset"}
        assert core_config.CONFIG_PATH.read_bytes() == before
        assert core_config.load_config()["search"]["favorite_folder"] == ""

    async def test_run_now_answers_before_the_round_is_done(self, app_sandbox):
        """DoD-2 / M4：來源卡著不回答，run-now 也要先回；絕不 await 整輪（分鐘等級，反向代理會先斷線）。"""
        answer = threading.Event()
        app_sandbox.sources(javbus=lambda number: answer.wait(5) and None)
        film = app_sandbox.film(app_sandbox.media / "fav" / "SONE-205.mp4")
        app_sandbox.write_config(search={"favorite_folder": str(film.parent)})
        # 不用 TestClient：它每個請求收掉自己的 event loop 時會等背景那一輪，量不出「先回」
        async with AsyncClient(transport=ASGITransport(app, client=("127.0.0.1", 1)), base_url="http://127.0.0.1") as http:
            response = await http.post("/api/search/auto-organize/run-now")
        assert response.json() == {"success": True, "reason": None}
        assert auto_organize_state.get_status()["running"] is True
        answer.set()
        async with asyncio.timeout(10):
            while auto_organize_state.get_status()["running"]:
                await asyncio.sleep(0.01)
        assert ("javbus", "SONE-205") in app_sandbox.asked  # 那一輪真的有跑

    def test_run_now_already_running_reason(self, client):
        """DoD-2：另一輪在跑 → already_running。"""
        # 用 run_now 佔住「正在跑」這個位子：它不讀 _last_manual_at，
        # 不會因為同檔前面的測試打過端點而被讓路擋掉。
        assert auto_organize_state.enter_cron("run_now") is True
        try:
            resp = client.post("/api/search/auto-organize/run-now")
            assert resp.status_code == 200
            assert resp.json() == {"success": False, "reason": "already_running"}
        finally:
            auto_organize_state.exit_cron()

    def test_lifespan_starts_auto_organize_task(self, app_sandbox):
        """DoD-13 / M8：lifespan 掛 auto_organize_task 強引用。"""
        async def hang_forever():
            await asyncio.Event().wait()

        with patch("web.app.auto_organize_loop", hang_forever), \
             patch("web.app._nfo_backfill_sync", return_value=None), \
             patch("web.app.startup_reconnect", return_value=None), \
             patch("web.app.source_reachability") as mock_sr:
            mock_sr.schedule_reprobe_if_stale = AsyncMock(return_value=None)
            with TestClient(app) as _client:
                task = getattr(app.state, "auto_organize_task", None)
                assert task is not None, "lifespan must create auto_organize_task"
                assert not task.done()
