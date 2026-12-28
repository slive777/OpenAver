"""Unit tests for core.busy_gate, BusyGateMiddleware, and auto_organize_state integration."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from core import auto_organize_state, busy_gate
from core.ai_services import post_ingest
from core.database import Video
from core.enricher import EnrichResult
from web.app import BusyGateMiddleware, app
from web.routers import scanner as scanner_router
from web.routers import scraper as scraper_router
from web.routers import translate as translate_router

EXPECTED_ROUTES = (
    ("POST", "/api/scrape-single", "organize"),
    ("POST", "/api/enrich-single", "enrich"),
    ("POST", "/api/batch-enrich", "enrich"),
    ("POST", "/api/scraper/fetch-samples", "images"),
    ("GET", "/api/gallery/generate", "scan"),
    ("GET", "/api/gallery/jellyfin-update", "images"),
    ("POST", "/api/gallery/forget-source", "scan"),
    ("POST", "/api/collection/fix-numbers/apply", "scan"),
    ("POST", "/api/config/switch-external-manager", "switch"),
    ("POST", "/api/config/rewrite-strm", "switch"),
)


@pytest.fixture(autouse=True)
def _reset_busy_and_cron():
    busy_gate.reset()
    auto_organize_state.exit_cron()
    yield
    auto_organize_state.exit_cron()
    busy_gate.reset()


def _call_mw(mw: BusyGateMiddleware, method: str, path: str) -> list[dict]:
    msgs: list[dict] = []

    async def recv():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(msg):
        msgs.append(msg)

    asyncio.run(mw({"type": "http", "method": method, "path": path}, recv, send))
    return msgs


def test_close_and_register_are_mutually_exclusive(monkeypatch):
    openapi_paths = app.openapi()["paths"]
    for method, path, kind in EXPECTED_ROUTES:
        assert method.lower() in openapi_paths[path]
        seen = []

        async def inner(scope, receive, send):
            seen.append(busy_gate.current())

        _call_mw(BusyGateMiddleware(inner), method, path)
        assert seen == [kind]
        assert busy_gate.current() is None

    assert busy_gate.try_enter("organize") is True
    assert busy_gate.try_enter("organize") is True
    busy_gate.leave("organize")
    auto_organize_state.exit_cron()
    assert busy_gate.current() == "organize"
    busy_gate.leave("organize")
    assert busy_gate.current() is None

    assert auto_organize_state.enter_cron("run_now") is True
    assert busy_gate.current() == "organize"
    assert busy_gate.try_close() == "organize"
    auto_organize_state.exit_cron()
    assert busy_gate.current() is None

    assert busy_gate.try_close() is None
    assert busy_gate.try_close() is None
    monkeypatch.setattr(busy_gate, "_now", lambda: 1e12)
    assert busy_gate.try_enter("organize") is False

    for method, path, _ in EXPECTED_ROUTES:
        called = False

        async def inner(scope, receive, send):
            nonlocal called
            called = True

        msgs = _call_mw(BusyGateMiddleware(inner), method, path)
        assert called is False
        assert msgs[0]["status"] == 503
        assert json.loads(msgs[1]["body"]) == {"success": False, "reason": "closing"}

    assert auto_organize_state.enter_cron("run_now") is False
    assert auto_organize_state.get_status()["running"] is False

    resp = TestClient(app).post("/api/scrape-single")
    assert resp.status_code == 503
    assert resp.json() == {"success": False, "reason": "closing"}
    monkeypatch.setattr("web.app.load_config", lambda: {"general": {"server_mode": False}})
    assert TestClient(app, client=("192.168.1.50", 50000)).post("/api/scrape-single").status_code == 403

    busy_gate.reset()
    judged = threading.Event()
    orig_current_locked = busy_gate._current_locked

    def delayed_current_locked():
        judged.set()
        time.sleep(0.1)
        return orig_current_locked()

    class YieldingLock:
        def __init__(self):
            self._inner = threading.Lock()

        def __enter__(self):
            return self._inner.__enter__()

        def __exit__(self, exc_type, exc, tb):
            self._inner.__exit__(exc_type, exc, tb)
            # 鎖不保證公平，不停這一下的話，「判閒與關閘拆成兩次上鎖」時原緒會立刻搶回鎖，測試照樣綠（實測過）
            time.sleep(0.05)

    monkeypatch.setattr(busy_gate, "_current_locked", delayed_current_locked)
    monkeypatch.setattr(busy_gate, "_lock", YieldingLock())

    entered: list[bool] = []

    def other():
        judged.wait(2)
        entered.append(busy_gate.try_enter("organize"))

    t = threading.Thread(target=other)
    t.start()
    closed = busy_gate.try_close()
    t.join()
    assert closed is None
    assert entered == [False]


@pytest.mark.parametrize("exc_cls", [OSError, asyncio.CancelledError, RuntimeError])
def test_registration_released_when_request_breaks(exc_cls):
    async def broken_inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"data: hi\n\n", "more_body": True})
        assert busy_gate.current() == "scan"
        raise exc_cls("boom")

    with pytest.raises(exc_cls):
        _call_mw(BusyGateMiddleware(broken_inner), "GET", "/api/gallery/generate")
    assert busy_gate.current() is None


def _poll_until(pred, what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return
        time.sleep(0.01)
    pytest.fail(f"timeout waiting for {what} (current={busy_gate.current()!r})")


def _wait_event(ev: threading.Event, what: str, timeout: float = 5.0) -> None:
    if not ev.wait(timeout):
        pytest.fail(f"timeout waiting for {what}")


def _stop_lanes(lanes_dict: dict) -> None:
    lanes = list(lanes_dict.values())
    for lane in lanes:
        lane.queue.put(None)
    for lane in lanes:
        if lane.thread is not None:
            lane.thread.join(5)


def test_busy_while_batch_or_background_work_is_unfinished(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(busy_gate, "_now", lambda: clock[0])

    # 1. translate: busy during handler and re-armed from return time
    seen_in_translate: list = []

    def fake_translate_cfg():
        seen_in_translate.append(busy_gate.current())
        clock[0] += 10.0
        return {"translate": {"enabled": False}}

    monkeypatch.setattr(translate_router, "load_config", fake_translate_cfg)
    r = TestClient(app).post("/api/translate", json={"text": "x", "batch_remaining": 1})
    assert r.status_code == 200
    assert seen_in_translate == ["organize"]
    assert busy_gate.current() == "organize"
    clock[0] = 110.0 + busy_gate.HOLD_SECONDS - 0.1
    assert busy_gate.current() == "organize"
    clock[0] = 110.0 + busy_gate.HOLD_SECONDS
    assert busy_gate.current() is None

    # 2. scrape-single: 1 holds, None keeps existing hold, 0 clears
    monkeypatch.setattr(
        scraper_router, "_readonly_source_error",
        lambda _p: {"success": False, "error": "x"},
    )
    client = TestClient(app)
    assert client.post("/api/scrape-single", json={"file_path": "/a.mp4", "batch_remaining": 1}).status_code == 200
    assert busy_gate.current() == "organize"
    assert client.post("/api/scrape-single", json={"file_path": "/a.mp4"}).status_code == 200
    assert busy_gate.current() == "organize"
    assert client.post("/api/scrape-single", json={"file_path": "/a.mp4", "batch_remaining": 0}).status_code == 200
    assert busy_gate.current() is None

    # 3. batch-enrich between chunks (items=[])
    monkeypatch.setattr(scraper_router, "load_config", lambda: {"gallery": {}, "scraper": {}})
    monkeypatch.setattr(scraper_router, "prefetch_dmm", lambda *_a, **_kw: type("Dmm", (), {"outcomes": {}})())
    monkeypatch.setattr(scraper_router, "_emit_notif", lambda *_a, **_kw: None)
    r1 = client.post("/api/batch-enrich", json={"items": [], "batch_remaining": 1})
    assert r1.status_code == 200
    assert busy_gate.current() == "enrich"
    r0 = client.post("/api/batch-enrich", json={"items": [], "batch_remaining": 0})
    assert r0.status_code == 200
    assert busy_gate.current() is None

    # 4. batch-enrich worker disconnect (writable & readonly)
    async def _run_disconnect(is_readonly: bool):
        started = threading.Event()
        release = threading.Event()

        def block(**_kw):
            started.set()
            release.wait(5)
            return EnrichResult(
                success=True, nfo_written=True, cover_written=False,
                extrafanart_written=0, fields_filled=["title"],
                source_used="javlibrary", error=None,
            )

        if is_readonly:
            monkeypatch.setattr(
                scraper_router, "load_config",
                lambda: {"gallery": {"directories": [{"path": "/ro", "readonly": True}], "path_mappings": {}}, "scraper": {}},
            )
            monkeypatch.setattr(
                scraper_router, "resolve_owning_output_root",
                lambda _u, _c: (object(), "/out", "file:///out"),
            )
            monkeypatch.setattr(scraper_router, "enrich_one_readonly", block)
            fp = "/ro/RO-1.mp4"
        else:
            monkeypatch.setattr(scraper_router, "load_config", lambda: {"gallery": {}, "scraper": {}})
            monkeypatch.setattr(scraper_router, "enrich_single", block)
            fp = "/w/W-1.mp4"

        req = scraper_router.BatchEnrichRequest(
            items=[{"file_path": fp, "number": "A-1"}],
            mode="fill_missing",
            batch_remaining=0,
        )
        resp = await scraper_router.batch_enrich_endpoint(req)

        async def _consume():
            async for _chunk in resp.body_iterator:
                pass

        task = asyncio.create_task(_consume())
        try:
            ok = await asyncio.to_thread(started.wait, 5)
            assert ok, "worker did not start"
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            assert busy_gate.current() == "enrich"
        finally:
            release.set()
        _poll_until(lambda: busy_gate.current() is None, "enrich worker leave")

    asyncio.run(_run_disconnect(False))
    asyncio.run(_run_disconnect(True))

    # 5. readonly scan worker continues after gen.close()
    scan_started = threading.Event()
    scan_release = threading.Event()

    def fake_produce(*_a, **_kw):
        scan_started.set()
        scan_release.wait(5)
        return None

    monkeypatch.setattr(scanner_router, "produce_source", fake_produce)
    src = type("Src", (), {"path": "/ro"})()
    gen = scanner_router._run_readonly_source(src, {}, None, {"source_errors": 0})
    next(gen)
    try:
        _wait_event(scan_started, "scan worker start")
        assert busy_gate.current() == "scan"
        gen.close()
        assert busy_gate.current() == "scan"
    finally:
        scan_release.set()
    _poll_until(lambda: busy_gate.current() is None, "scan worker leave")

    # 6. background translate queued -> running -> finished
    lanes: dict = {}
    monkeypatch.setattr(post_ingest, "_LANES", lanes)
    t_started = threading.Event()
    t_release = threading.Event()
    uri = "file:///videos/ABC-123.mp4"
    row = Video(path=uri, number="ABC-123", title="これはテスト", original_title="これはテスト",
                cover_path="file:///c.jpg", nfo_mtime=1.0, maker="")

    class _Repo:
        def get_by_path(self, _p):
            return row

    monkeypatch.setattr(post_ingest, "load_config", lambda: {"translate": {"enabled": True}, "general": {"locale": "zh-TW"}})
    monkeypatch.setattr(post_ingest, "VideoRepository", lambda: _Repo())

    def fake_job_translate(_ctx):
        t_started.set()
        t_release.wait(5)

    monkeypatch.setattr(post_ingest, "_job_translate", fake_job_translate)
    try:
        post_ingest.run_translate_after_first_ingest(uri, route="readonly_scan")
        assert busy_gate.current() == "translate"
        _wait_event(t_started, "translate job start")
        assert busy_gate.current() == "translate"
        t_release.set()
        _poll_until(lambda: busy_gate.current() is None, "translate job leave")
    finally:
        t_release.set()
        _stop_lanes(lanes)

    # 7. hold + registration overlap, and note_batch after close
    assert busy_gate.try_enter("organize") is True
    busy_gate.note_batch("organize", 1)
    busy_gate.note_batch("organize", 0)
    assert busy_gate.current() == "organize"
    busy_gate.leave("organize")
    assert busy_gate.current() is None
    assert busy_gate.try_close() is None
    busy_gate.note_batch("organize", 5)
    assert busy_gate.try_close() is None


def test_busy_registration_and_hold_are_released(monkeypatch):
    # hold released on 0 and invalid values return 422
    with busy_gate.batch_hold("organize", 1):
        assert busy_gate.current() == "organize"
    assert busy_gate.current() == "organize"
    with busy_gate.batch_hold("organize", 0):
        assert busy_gate.current() is None

    monkeypatch.setattr(
        scraper_router, "_readonly_source_error",
        lambda _p: {"success": False, "error": "x"},
    )
    client = TestClient(app)
    assert client.post("/api/scrape-single", json={"file_path": "/a.mp4", "batch_remaining": -1}).status_code == 422
    assert client.post("/api/scrape-single", json={"file_path": "/a.mp4", "batch_remaining": "abc"}).status_code == 422

    # registered releases on normal return and exception
    @busy_gate.registered("enrich", "refused")
    def ok_fn():
        assert busy_gate.current() == "enrich"
        return "ok"

    assert ok_fn() == "ok"
    assert busy_gate.current() is None

    @busy_gate.registered("enrich", "refused")
    def boom_fn():
        assert busy_gate.current() == "enrich"
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        boom_fn()
    assert busy_gate.current() is None

    # post_ingest translate releases when job raises
    lanes: dict = {}
    monkeypatch.setattr(post_ingest, "_LANES", lanes)
    started = threading.Event()
    release = threading.Event()

    def raising_job():
        started.set()
        release.wait(5)
        raise RuntimeError("job fail")

    try:
        post_ingest._submit("translate", raising_job)
        assert busy_gate.current() == "translate"
        _wait_event(started, "raising job start")
        assert busy_gate.current() == "translate"
        release.set()
        _poll_until(lambda: busy_gate.current() is None, "raising translate job leave")
    finally:
        release.set()
        _stop_lanes(lanes)

    # after try_close: registered refuses without calling fn; _submit skips without leaving count
    assert busy_gate.try_close() is None
    called = False

    @busy_gate.registered("enrich", "refused")
    def never_fn():
        nonlocal called
        called = True
        return "ok"

    assert never_fn() == "refused"
    assert called is False

    closed_lanes: dict = {}
    monkeypatch.setattr(post_ingest, "_LANES", closed_lanes)
    ran: list[bool] = []

    def plain_job():
        ran.append(True)

    try:
        post_ingest._submit("translate", plain_job)
        _poll_until(
            lambda: all(lane.queue.unfinished_tasks == 0 for lane in list(closed_lanes.values())),
            "closed translate lane idle",
        )
        assert ran == []
        assert busy_gate.current() is None
    finally:
        _stop_lanes(closed_lanes)
