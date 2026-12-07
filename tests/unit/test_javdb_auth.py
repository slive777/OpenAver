"""TASK-210b-T2：javdb_auth 行為測試（isolate_secret_store 隔離真庫）。"""

import sqlite3

import pytest

from core import secret_store
from core.scrapers import javdb_auth

_TOKEN = "aaa.bbb.ccc"
_NEW_TOKEN = "ddd.eee.fff"
_OLD_TOKEN = "aaa.bbb.ccc"


def test_login_logout_roundtrip_no_leak(isolate_secret_store):
    javdb_auth.save_login("alice", _TOKEN)
    st = javdb_auth.status()
    assert st == {"logged_in": True, "username": "alice", "state": "ok"}
    for segment in _TOKEN.split("."):
        assert segment not in str(st)
    assert javdb_auth.probe_credential() == (_TOKEN, "alice")
    with pytest.raises(ValueError, match="invalid token shape"):
        javdb_auth.save_login("u", "bad token\n")
    with pytest.raises(ValueError, match="invalid token shape"):
        javdb_auth.save_login("u", "a.b")
    assert javdb_auth.probe_credential() == (_TOKEN, "alice")
    javdb_auth.clear_login()
    assert not any(name.startswith("javdb.") for name in secret_store.snapshot())


@pytest.mark.parametrize("case", ["stale", "missing"])
def test_mark_ignores_stale_or_missing_token(isolate_secret_store, case):
    if case == "stale":
        javdb_auth.save_login("u", _NEW_TOKEN)
        javdb_auth.mark_disabled(_OLD_TOKEN)
        assert javdb_auth.status()["state"] == "ok"
        assert javdb_auth.probe_credential() == (_NEW_TOKEN, "u")
    else:
        javdb_auth.mark_disabled("x.y.z")
        assert not any(name.startswith("javdb.") for name in secret_store.snapshot())


@pytest.mark.parametrize("error", [
    secret_store.SecretStoreError("boom"),
    sqlite3.OperationalError("database is locked"),
])
def test_mark_write_failure_never_raises(isolate_secret_store, monkeypatch, error):
    javdb_auth.save_login("u", _TOKEN)

    def _boom(*args, **kwargs):
        raise error

    with monkeypatch.context() as patch:
        patch.setattr(secret_store, "apply_changes", _boom)
        javdb_auth.mark_disabled(_TOKEN)
        assert javdb_auth.status()["state"] == "ok"

    javdb_auth.mark_disabled(_TOKEN)
    assert javdb_auth.status()["state"] == "disabled"


def test_disabled_persists_and_never_auto_recovers(javdb_logged_in):
    token, username = javdb_logged_in
    javdb_auth.mark_disabled(token)
    secret_store.reset_state_for_tests()
    secret_store.prime()
    with javdb_auth.login_scope(True):
        assert javdb_auth.get_credential() is None
    assert javdb_auth.status()["state"] == "disabled"
    javdb_auth.save_login(username, token)
    javdb_auth.mark_disabled("ddd.eee.fff")
    assert javdb_auth.status()["state"] == "ok"
    javdb_auth.clear_login()
    javdb_auth.mark_disabled(token)
    assert not any(name.startswith("javdb.") for name in secret_store.snapshot())
