"""Unit tests for windows.update_channel."""

import os
import threading
import time

import pytest

from core import busy_gate
from windows import update_channel


@pytest.fixture(autouse=True)
def _reset_busy_gate():
    busy_gate.reset()
    yield
    busy_gate.reset()


def test_leftover_ask_does_not_close_new_app(tmp_path, monkeypatch):
    monkeypatch.setattr(update_channel, "install_dir", lambda: tmp_path)
    monkeypatch.setattr(update_channel, "POLL_SECONDS", 0.02)
    app = tmp_path / "app"
    up = tmp_path / ".up"
    app.mkdir()
    up.mkdir()
    ask = up / f"ask-{os.getpid()}"
    ask.write_bytes(b"")

    quit_event = threading.Event()
    thread = update_channel.start(str(app), quit_event.set)
    try:
        assert not quit_event.wait(0.5)
        assert not ask.exists()

        ask.write_bytes(b"")
        assert quit_event.wait(3)
    finally:
        if thread is not None:
            thread.join(timeout=1)


def test_busy_answers_and_stays_open(tmp_path, monkeypatch):
    monkeypatch.setattr(update_channel, "install_dir", lambda: tmp_path)
    monkeypatch.setattr(update_channel, "POLL_SECONDS", 0.02)
    app = tmp_path / "app"
    up = tmp_path / ".up"
    app.mkdir()
    up.mkdir()
    pid = os.getpid()
    ask = up / f"ask-{pid}"
    took = up / f"took-{pid}"
    ans = up / f"ans-{pid}"

    assert busy_gate.try_enter("scan") is True
    quit_event = threading.Event()
    thread = update_channel.start(str(app), quit_event.set)
    try:
        ask.write_bytes(b"")
        deadline = time.monotonic() + 3.0
        while not ans.exists() and time.monotonic() < deadline:
            time.sleep(0.01)

        assert ans.exists()
        assert ans.read_bytes() == b"busy scan\n"
        assert not quit_event.is_set()
        assert not ask.exists()
        assert took.exists()

        busy_gate.leave("scan")
        ans.unlink()
        took.unlink()
        ask.write_bytes(b"")
        assert quit_event.wait(3)
    finally:
        if thread is not None:
            thread.join(timeout=1)
