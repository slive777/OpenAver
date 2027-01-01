"""165-T7a：custom:<id> 進 search_jav 的接線——gate 才放行、快照一致、auto 不碰、錯誤分類上拋。"""

import shutil

import pytest

import core.scraper as scraper_mod
from core.custom_source import registry, state
from core.scrapers.errors import CustomSourceRefused, SourceParseEmpty
from core.scrapers.models import Video
from tests.unit._custom_source_fake import FakeTransport, page
from tests.unit._custom_source_pages import FIXTURE_DIR, PAGES

NUMBER = "SONE-205"
OG_URL = "https://single-og.example/sone-205"
TS_SEARCH = "https://two-step.example/search/SONE-205"
TS_UC = "https://two-step.example/video/sone-205uc/"
TS_C = "https://two-step.example/video/sone-205c/"


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr("core.public_target.resolve_host", lambda host: ["8.8.8.8"])
    monkeypatch.setattr("core.custom_source.fetch.rate_limit", lambda delay=0: None)


@pytest.fixture
def env(app_sandbox, monkeypatch):
    monkeypatch.setattr(state, "_gens", {})
    monkeypatch.setattr(state, "_running_id", None)
    return app_sandbox.root


def _wire(monkeypatch, routes):
    transport = FakeTransport(routes)
    monkeypatch.setattr("core.custom_source.interpret.make_transport", lambda *a, **k: transport)
    return transport


def _put(root, name, text=None):
    d = root / "custom_sources"
    d.mkdir(exist_ok=True)
    if text is None:
        shutil.copy(FIXTURE_DIR / f"{name}.yaml", d / f"{name}.yaml")
    else:
        (d / f"{name}.yaml").write_text(text, encoding="utf-8")
    return d / f"{name}.yaml"


def _pass(sid, enabled=True):
    loaded = registry.load_one(sid)
    result = {"total": 1, "failed": 0, "cases": [{"index": 0, "number": NUMBER, "passed": True, "mismatches": []}]}
    assert state.record_result(sid, loaded.sha256, "passed", result, state.get_gen(sid))
    assert state.set_enabled(sid, bool(enabled), loaded.sha256)  # 通過即啟用（165-T16），未啟用要明確關閉


def _ready_og(env, monkeypatch, routes=None):
    _put(env, "single-og")
    _pass("single-og")
    return _wire(monkeypatch, routes or {OG_URL: page(PAGES["single-og"])})


# ---- gate 四種拒絕：各用不同來源狀態（BE-TEST-23），不 stub check_usable ----

def _s_unverified(env):
    _put(env, "single-og")
    return "single-og", NUMBER


def _s_disabled(env):
    _put(env, "single-og")
    _pass("single-og", enabled=False)
    return "single-og", NUMBER


@pytest.mark.parametrize("setup,reason", [
    (_s_unverified, "unverified"), (_s_disabled, "disabled"),
])
def test_gate_refusals_raise_and_never_send(env, monkeypatch, setup, reason):
    sid, number = setup(env)
    transport = _wire(monkeypatch, {OG_URL: page(PAGES["single-og"])})
    with pytest.raises(CustomSourceRefused) as ei:
        scraper_mod.search_jav(number, source=f"custom:{sid}", surface_access_errors=True)
    assert ei.value.reason == reason
    assert scraper_mod.search_jav(number, source=f"custom:{sid}", surface_access_errors=False) is None
    assert transport.calls == []


def test_passing_gate_sends_and_returns_dict(env, monkeypatch):
    transport = _ready_og(env, monkeypatch)
    result = scraper_mod.search_jav(NUMBER, source="custom:single-og", surface_access_errors=True)
    assert transport.calls == [OG_URL]
    assert result["_source"] == "custom:single-og"


@pytest.mark.parametrize("bad", ["custom:../x", ])
def test_malformed_ids_return_none_without_raise(env, monkeypatch, bad):
    transport = _wire(monkeypatch, {})
    assert scraper_mod.search_jav(NUMBER, source=bad, surface_access_errors=True) is None
    assert transport.calls == []


def test_parse_empty_surfaces_only_when_requested(env, monkeypatch):
    _ready_og(env, monkeypatch, {OG_URL: page("<html><body>redesigned</body></html>")})
    with pytest.raises(SourceParseEmpty):
        scraper_mod.search_jav(NUMBER, source="custom:single-og", surface_access_errors=True)
    assert scraper_mod.search_jav(NUMBER, source="custom:single-og", surface_access_errors=False) is None


# ---- auto 路徑不碰 custom ----

def test_auto_ignores_custom_files(app_sandbox, env, monkeypatch):
    transport = _wire(monkeypatch, {})
    app_sandbox.sources(dmm=None, javbus=None)
    for _ in ("還沒有自訂來源", "放了一個通過驗證、開著的"):
        app_sandbox.asked.clear()
        assert scraper_mod.search_jav(NUMBER, source="auto") is None
        assert app_sandbox.asked == [("dmm", NUMBER), ("javbus", NUMBER)]
        _put(env, "single-og")
        _pass("single-og")
    assert transport.calls == []


# ---- 兩個 wrapper ----

def _two_step_ready(env, monkeypatch):
    _put(env, "two-step")
    _pass("two-step")
    return _wire(monkeypatch, {
        TS_SEARCH: page(PAGES["two-step-search"]),
        TS_UC: page(PAGES["two-step-detail-a"]), TS_C: page(PAGES["two-step-detail-b"]),
    })


def test_search_custom_versions_returns_two_legacy_dicts(env, monkeypatch):
    _two_step_ready(env, monkeypatch)
    versions = scraper_mod.search_custom_versions("custom:two-step", NUMBER)
    assert len(versions) == 2
    assert all(isinstance(v, dict) and v.get("number") for v in versions)


def test_fetch_custom_by_detail_url_same_site_and_cross_domain(env, monkeypatch):
    transport = _two_step_ready(env, monkeypatch)
    video = scraper_mod.fetch_custom_by_detail_url("custom:two-step", TS_UC, NUMBER)
    assert isinstance(video, Video) and video.source == "custom:two-step"
    transport.calls.clear()
    evil = "https://evil.example/video/x/"
    with pytest.raises(RuntimeError) as ei:
        scraper_mod.fetch_custom_by_detail_url("custom:two-step", evil, NUMBER)
    assert "blocked_target" in str(ei.value)
    assert transport.calls == []


@pytest.mark.parametrize("call", [
    lambda: scraper_mod.search_custom_versions("custom:single-og", NUMBER),
    lambda: scraper_mod.fetch_custom_by_detail_url("custom:single-og", OG_URL, NUMBER),
])
def test_wrappers_refuse_unverified(env, monkeypatch, call):
    _put(env, "single-og")
    transport = _wire(monkeypatch, {OG_URL: page(PAGES["single-og"])})
    with pytest.raises(CustomSourceRefused) as ei:
        call()
    assert ei.value.reason == "unverified" and transport.calls == []


# ---- access_error_info 顯示名 ----


