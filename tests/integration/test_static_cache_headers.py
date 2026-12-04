"""
契約測試：/static mount 的 Cache-Control: no-cache + ETag-based revalidation；
版本前綴 mount 的 immutable 長快取；渲染頁靜態引用帶目前前綴。

依 CLAUDE.md「Lint 守衛規則」：此為「mount ↔ response header API contract」→ pytest 正確，非 eslint 範疇。
"""
import pytest

from web.static_cache import STATIC_CACHE_CONTROL, STATIC_PREFIX


@pytest.fixture
def _access_auth_tmp(tmp_path, monkeypatch):
    """/help 會 load_snapshot；本檔隔離，不改 conftest。"""
    import core.access_auth as access_auth

    monkeypatch.setattr("core.access_auth.get_db_path", lambda: tmp_path / "access.db")
    access_auth.ensure_schema()
    access_auth.reset_state_for_tests()
    yield
    access_auth.reset_state_for_tests()


def test_static_css_has_no_cache(client):
    resp = client.get("/static/css/theme.css")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-cache"
    assert "etag" in resp.headers  # ETag-based revalidation 仍在


def test_versioned_prefix_is_immutable(client):
    css = client.get(f"{STATIC_PREFIX}/css/theme.css")
    assert css.status_code == 200
    assert css.headers["cache-control"] == STATIC_CACHE_CONTROL
    assert "immutable" in css.headers["cache-control"]
    etag = css.headers["etag"]
    css304 = client.get(f"{STATIC_PREFIX}/css/theme.css", headers={"If-None-Match": etag})
    assert css304.status_code == 304
    assert css304.headers["cache-control"] == STATIC_CACHE_CONTROL
    js = client.get(f"{STATIC_PREFIX}/js/pages/showcase/main.js")
    assert js.status_code == 200
    assert js.headers["content-type"].startswith("text/javascript")
    legacy = client.get("/static/css/theme.css")
    assert legacy.status_code == 200
    assert legacy.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize(
    "path",
    ["/search", "/showcase", "/scanner", "/settings", "/help", "/insights"],
)
def test_rendered_pages_use_versioned_prefix(client, _access_auth_tmp, path):
    resp = client.get(path)
    assert resp.status_code == 200
    body = resp.text
    # [lint-guard: pytest-justified] 渲染後 HTTP 回應：版本前綴由 Jinja loader 在執行期注入，lint 讀原始碼驗不到。
    assert f'"{STATIC_PREFIX}/' in body
    stripped = body.replace(f'"{STATIC_PREFIX}/', '"').replace(f"'{STATIC_PREFIX}/", "'")
    # [lint-guard: pytest-justified] 剝掉版本前綴後不得殘留裸 /static/（執行期渲染結果，lint 驗不到）。
    assert '"/static/' not in stripped
    # [lint-guard: pytest-justified] 剝掉版本前綴後不得殘留裸 /static/（執行期渲染結果，lint 驗不到）。
    assert "'/static/" not in stripped
