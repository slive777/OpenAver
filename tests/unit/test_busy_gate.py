"""Unit tests for core.busy_gate, BusyGateMiddleware, and auto_organize_state integration."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from core import auto_organize_state, busy_gate
from web.app import BusyGateMiddleware, app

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
