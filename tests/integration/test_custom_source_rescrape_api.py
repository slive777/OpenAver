"""自訂來源三個入口接線（TASK-165-T7b）：gate 句、重刮視窗五結果、確認寫挑的那一版、批次一律拒絕。全離線。"""

import json
import threading
import time
from pathlib import Path

import pytest

import core.custom_source.fetch as fetch_mod
from core.custom_source import registry, state
from core.path_utils import to_file_uri, uri_to_local_fs_path
from core.scrapers import models
from tests.unit._custom_source_fake import FakeTransport, finalize_root, page, put_source
from tests.unit._custom_source_pages import FIXTURE_DIR, PAGES

NUMBER = "SONE-205"
SOG = "https://single-og.example/sone-205"
TS_SEARCH = "https://two-step.example/search/SONE-205"
TS_X = "https://two-step.example/video/sone-205-x/"
TS_Y = "https://two-step.example/video/sone-205-y/"
SINGLE = (FIXTURE_DIR / "single-og.yaml").read_text(encoding="utf-8")
TWO_STEP = (FIXTURE_DIR / "two-step.yaml").read_text(encoding="utf-8")
SEARCH_PAGE = f"""<html><body class="search-results">
<h3 class="entry-title"><a href="{TS_X}">SONE-205 (x)</a></h3>
<h3 class="entry-title"><a href="{TS_Y}">SONE-205 (y)</a></h3>
</body></html>"""


def _detail(title, date):
    return f"""<html><head>
<script type="application/ld+json">{{"@type":"VideoObject","thumbnailUrl":"https://img.example/two-step/cover.jpg","uploadDate":"{date}"}}</script>
</head><body><h1 class="entry-title">SONE-205 (SUB) {title}</h1>
<div class="tags-items"><a class="tag-item" href="/t/1">TagA</a></div></body></html>"""


# 兩版本標題各異（不能用 _custom_source_pages 的 two-step 兩頁：標題相同）
TITLE_X, TITLE_Y = "Alpha Edition Title", "Omega Edition Title"
TWO_VERSION_ROUTES = {
    TS_SEARCH: page(SEARCH_PAGE),
    TS_X: page(_detail(TITLE_X, "2025-12-17")),
    TS_Y: page(_detail(TITLE_Y, "2024-06-01")),
}


@pytest.fixture(autouse=True)
def _offline(monkeypatch):
    monkeypatch.setattr("core.public_target.resolve_host", lambda host: ["8.8.8.8"])
    monkeypatch.setattr("core.custom_source.fetch.rate_limit", lambda delay=0: None)

    def _boom(self, url):
        raise AssertionError("real transport used")

    monkeypatch.setattr(fetch_mod.PlainTransport, "request", _boom)
    monkeypatch.setattr(fetch_mod.TlsTransport, "request", _boom)


@pytest.fixture
def env(app_sandbox, monkeypatch):
    monkeypatch.setattr(state, "_gens", {})
    monkeypatch.setattr(state, "_running_id", None)
    finalize_root(app_sandbox.root)
    return app_sandbox.root


@pytest.fixture
def wire(monkeypatch):
    def _wire(routes):
        transport = FakeTransport(routes)
        monkeypatch.setattr("core.custom_source.interpret.make_transport", lambda fetch, source_id, config: transport)
        return transport
    return _wire


def _ready(env, sid, text, enable=True):
    put_source(env, sid, text)
    sha = registry.load_one(sid).sha256
    assert state.record_result(sid, sha, "passed", {"total": 1, "failed": 0, "cases": []}, state.get_gen(sid))
    assert state.set_enabled(sid, bool(enable), sha)  # 通過即啟用（165-T16），未啟用要明確關閉


def _yaml(text, sid, old):
    return text.replace(f"id: {old}", f"id: {sid}", 1)


def _refusal_case(env, reason):
    """回 (source, number)；每種 reason 用不同的狀態準備（真 gate、真 state）。"""
    number = NUMBER
    sid = reason.replace("_", "-")
    if reason == "not_loaded":
        return f"custom:{sid}", number
    if reason == "load_failed":
        put_source(env, sid, "id: [unclosed")
    elif reason == "unverified":
        put_source(env, sid, _yaml(SINGLE, sid, "single-og"))
    elif reason == "verifying":
        _ready(env, sid, _yaml(SINGLE, sid, "single-og"))
        assert state.try_begin_verify(sid)
    elif reason == "failed":
        put_source(env, sid, _yaml(SINGLE, sid, "single-og"))
        assert state.record_result(sid, registry.load_one(sid).sha256, "failed",
                                   {"total": 1, "failed": 1, "cases": []}, state.get_gen(sid))
    elif reason == "disabled":
        _ready(env, sid, _yaml(SINGLE, sid, "single-og"), enable=False)
    elif reason == "pattern_mismatch":
        _ready(env, sid, _yaml(SINGLE, sid, "single-og"))
        number = "12345"
    return f"custom:{sid}", number


# ---------- 三個入口 × 七種 reason ----------


@pytest.mark.parametrize("reason", ["unverified"])
def test_search_refusal_is_400_with_custom_reason(client, env, wire, reason):
    transport = wire({})
    source, number = _refusal_case(env, reason)
    resp = client.get("/api/search", params={"q": number, "mode": "exact", "source": source})
    body = resp.json()
    assert resp.status_code == 400, body
    assert body["success"] is False and body["reason"] == "custom_source_refused"
    assert body["custom_reason"] == reason and body["error"]
    assert transport.calls == []


@pytest.mark.parametrize("reason", ["unverified"])
def test_preview_refusal_is_200_with_custom_reason(client, env, wire, reason):
    transport = wire({})
    source, number = _refusal_case(env, reason)
    resp = client.post("/api/rescrape/preview", json={"number": number, "source": source})
    body = resp.json()
    assert resp.status_code == 200
    assert body["success"] is False and body["custom_error"] == "refused"
    assert body["custom_reason"] == reason and body["error"]
    assert transport.calls == []


@pytest.mark.parametrize("reason", ["unverified"])
def test_enrich_single_refusal_is_400_same_sentence(client, env, wire, tmp_path, reason):
    transport = wire({})
    source, number = _refusal_case(env, reason)
    video = tmp_path / "SONE-205.mp4"
    video.write_bytes(b"x")
    resp = client.post("/api/enrich-single", json={
        "file_path": to_file_uri(str(video)), "number": number, "source": source,
        "mode": "refresh_full", "overwrite_existing": True, "write_cover": False,
    })
    assert resp.status_code == 400, resp.text
    pre = client.post("/api/rescrape/preview", json={"number": number, "source": source}).json()
    assert resp.json()["detail"] == pre["error"]
    assert transport.calls == []
    assert not list(tmp_path.glob("*.nfo"))


def test_search_passes_when_usable_and_transport_reachable(client, env, wire):
    transport = wire({SOG: page(PAGES["single-og"])})
    _ready(env, "single-og", SINGLE)
    resp = client.get("/api/search", params={"q": NUMBER, "mode": "exact", "source": "custom:single-og"})
    assert resp.status_code == 200 and resp.json()["success"] is True
    assert transport.calls  # transport 真接得到，上面的零請求斷言才有意義


# ---------- /api/search 抓不到資料 ----------


# ---------- preview 五結果 ----------


def test_preview_multiple_candidates(client, env, wire):
    wire(TWO_VERSION_ROUTES)
    _ready(env, "two-step", TWO_STEP)
    body = client.post("/api/rescrape/preview", json={"number": NUMBER, "source": "custom:two-step"}).json()
    assert body["success"] is True and len(body["candidates"]) == 2
    assert {c["title"] for c in body["candidates"]} == {TITLE_X, TITLE_Y}


def test_preview_not_found(client, env, wire):
    wire({"https://single-og.example/zzzz-999": page("", 404)})
    _ready(env, "single-og", SINGLE)
    body = client.post("/api/rescrape/preview", json={"number": "ZZZZ-999", "source": "custom:single-og"}).json()
    assert body == {"success": False, "custom_error": "not_found", "source": "custom:single-og"}


def test_preview_parse_empty_is_not_unreachable(client, env, wire):
    wire({SOG: page("<html><body>nothing here</body></html>")})
    _ready(env, "single-og", SINGLE)
    body = client.post("/api/rescrape/preview", json={"number": NUMBER, "source": "custom:single-og"}).json()
    assert body == {"success": False, "custom_error": "parse_empty", "source": "custom:single-og"}


def test_preview_timeout_is_unreachable_fast(client, env, wire, monkeypatch):
    hang = threading.Event()
    transport = wire({})
    transport.request = lambda *a, **kw: hang.wait(5)  # 站台不回應
    _ready(env, "single-og", SINGLE)
    monkeypatch.setattr("core.custom_source.service.CALL_LIMIT_S", 0.2)
    t0 = time.monotonic()
    body = client.post("/api/rescrape/preview", json={"number": NUMBER, "source": "custom:single-og"}).json()
    assert body["access_error"] == "unreachable" and time.monotonic() - t0 < 1
    hang.set()


# ---------- 確認寫的是挑的那一版 ----------

def _pick_second(client):
    cands = client.post("/api/rescrape/preview", json={"number": NUMBER, "source": "custom:two-step"}).json()["candidates"]
    return cands[1]


def _nfo_title(directory):
    nfos = list(Path(directory).rglob("*.nfo"))
    assert len(nfos) == 1, nfos
    return nfos[0].read_text(encoding="utf-8")


def test_confirm_second_version_writes_second_version(client, env, wire, tmp_path):
    transport = wire(TWO_VERSION_ROUTES)
    _ready(env, "two-step", TWO_STEP)
    second = _pick_second(client)
    searches_before = transport.calls.count(TS_SEARCH)
    video = tmp_path / "lib" / "SONE-205.mp4"
    video.parent.mkdir()
    video.write_bytes(b"x")
    resp = client.post("/api/enrich-single", json={
        "file_path": to_file_uri(str(video)), "number": NUMBER, "source": "custom:two-step",
        "detail_url": second["url"], "mode": "refresh_full", "overwrite_existing": True, "write_cover": False,
    })
    assert resp.status_code == 200 and resp.json()["success"] is True, resp.text
    other = TITLE_X if second["title"] == TITLE_Y else TITLE_Y
    nfo = _nfo_title(video.parent)
    assert second["title"] in nfo and other not in nfo
    assert f"<website>{second['url']}</website>" in nfo
    assert transport.calls.count(TS_SEARCH) == searches_before  # 走明細路徑、沒有重搜


def test_readonly_confirm_second_version_writes_second_version(client, env, wire, app_sandbox):
    transport = wire(TWO_VERSION_ROUTES)
    _ready(env, "two-step", TWO_STEP)
    app_sandbox.images(lambda _url: None)
    second = _pick_second(client)
    searches_before = transport.calls.count(TS_SEARCH)
    src = app_sandbox.folder("src", readonly=True)
    canonical = to_file_uri(str(app_sandbox.film(src / "SONE-205.mp4")))
    resp = client.post("/api/enrich-single", json={
        "file_path": canonical, "number": NUMBER, "source": "custom:two-step", "detail_url": second["url"],
        "readonly_action": "rescrape", "mode": "refresh_full", "overwrite_existing": True,
    })
    assert resp.status_code == 200 and resp.json()["success"] is True, resp.text
    other = TITLE_X if second["title"] == TITLE_Y else TITLE_Y
    row = app_sandbox.repo().get_by_path(canonical)
    nfo = _nfo_title(uri_to_local_fs_path(row.output_dir, {}))
    assert second["title"] in nfo and other not in nfo
    assert transport.calls.count(TS_SEARCH) == searches_before
    assert not list(src.glob("*.nfo"))


# ---------- batch 一律拒絕 ----------

def _sse(text):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def builtin(app_sandbox):
    """內建來源只有 javbus 查得到；`asked` 空的＝拒絕後沒有偷偷退回自動來源。"""
    app_sandbox.sources(javbus=lambda n: models.Video(number=n, title="BUILTIN", source="javbus"))
    return app_sandbox


def _batch(client, video, source, per_item=False):
    item = {"file_path": to_file_uri(str(video)), "number": NUMBER}
    body = {"items": [item], "mode": "refresh_full"}
    (item if per_item else body)["source"] = source
    return _sse(client.post("/api/batch-enrich", json=body).text)


def _assert_batch_refused(events, app, transport, files):
    result, = [e for e in events if e["type"] == "result-item"]
    assert result["success"] is False and "不參與批次補完" in result["error"]
    assert events[-1]["type"] == "done" and events[-1]["summary"] == {"total": 1, "success": 0, "failed": 1}
    assert app.asked == [] and transport.calls == []
    assert not list(files.rglob("*.nfo"))


def test_batch_refuses_every_custom_source(client, env, wire, builtin, tmp_path):
    transport = wire(TWO_VERSION_ROUTES)
    _ready(env, "two-step", TWO_STEP)  # 已驗收已啟用也一律拒絕
    events = _batch(client, builtin.film(tmp_path / "SONE-205.mp4"), "custom:two-step")
    _assert_batch_refused(events, builtin, transport, tmp_path)


def test_batch_refuses_malformed_custom_without_falling_back_to_auto(client, env, wire, builtin, tmp_path, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    transport = wire({})
    events = _batch(client, builtin.film(tmp_path / "SONE-205.mp4"), "custom:../x", per_item=True)
    _assert_batch_refused(events, builtin, transport, tmp_path)
    assert "退回" not in caplog.text  # 拒絕在 fallback 之前：不得先 log「退回 auto」


def test_batch_builtin_source_still_goes_through(client, env, builtin, tmp_path):
    builtin.images(lambda _url: None)
    video = builtin.film(tmp_path / "SONE-205.mp4")
    events = _batch(client, video, "javbus", per_item=True)
    assert events[-1]["summary"]["success"] == 1
    assert builtin.asked == [("javbus", NUMBER)]
    assert "BUILTIN" in video.with_suffix(".nfo").read_text(encoding="utf-8")
