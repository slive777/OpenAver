"""TASK-227a-T3: DMM disabled startup reminder (once per DB via app_meta)."""
from __future__ import annotations

import json
import sqlite3
from unittest.mock import Mock

import pytest

import core.config as core_config
import core.database.connection as db_conn
import web.app as webapp
from core.database.connection import init_db
from core.database import clear_all_notifications


def _set_sources(cfg_path, enabled_map: dict[str, bool]) -> None:
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["sources"] = [
        {"id": sid, "name": sid, "type": "builtin", "enabled": enabled, "order": idx}
        for idx, (sid, enabled) in enumerate(enabled_map.items())
    ]
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")


def _has_marker(db_path) -> bool:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM app_meta WHERE key = 'dmm_disabled_reminder'"
        ).fetchone()
        return row is not None
    finally:
        conn.close()


@pytest.fixture
def env(tmp_path, monkeypatch, temp_config_path):
    db_path = tmp_path / "t.db"
    init_db(db_path)
    monkeypatch.setattr(db_conn, "get_db_path", lambda: db_path)
    emit = Mock()
    monkeypatch.setattr(webapp, "emit_notification", emit)
    return db_path, temp_config_path, emit


def test_dmm_reminder_sent_once(env):
    db_path, cfg_path, emit = env
    _set_sources(cfg_path, {"dmm": False, "javbus": True})

    webapp._maybe_notify_dmm_disabled()
    emit.assert_called_once_with(
        "info", "notif.dmm_disabled", message="", url="/settings#sources"
    )

    webapp._maybe_notify_dmm_disabled()
    clear_all_notifications(db_path=db_path)
    webapp._maybe_notify_dmm_disabled()
    assert emit.call_count == 1


@pytest.mark.parametrize("case", ["dmm_on", "uncensored", "factory_default"])
def test_dmm_reminder_not_sent(env, tmp_path, monkeypatch, case):
    db_path, cfg_path, emit = env
    if case == "dmm_on":
        _set_sources(cfg_path, {"dmm": True, "javbus": True})
    elif case == "uncensored":
        _set_sources(
            cfg_path, {"dmm": False, "javbus": False, "jav321": False, "javdb": False}
        )
    else:
        fresh_dir = tmp_path / "fresh"
        fresh_dir.mkdir()
        cfg_path = fresh_dir / "config.json"
        monkeypatch.setattr(core_config, "CONFIG_PATH", cfg_path)

    webapp._maybe_notify_dmm_disabled()
    assert emit.call_count == 0
    assert _has_marker(db_path)

    _set_sources(cfg_path, {"dmm": False, "javbus": True})
    webapp._maybe_notify_dmm_disabled()
    assert emit.call_count == 0


def test_dmm_reminder_failure_does_not_block(env, monkeypatch):
    _, cfg_path, emit = env
    _set_sources(cfg_path, {"dmm": False, "javbus": True})
    real_load = webapp.load_config
    monkeypatch.setattr(webapp, "load_config", Mock(side_effect=RuntimeError("boom")))

    webapp._maybe_notify_dmm_disabled()
    assert emit.call_count == 0

    monkeypatch.setattr(webapp, "load_config", real_load)
    webapp._maybe_notify_dmm_disabled()
    emit.assert_called_once_with(
        "info", "notif.dmm_disabled", message="", url="/settings#sources"
    )
