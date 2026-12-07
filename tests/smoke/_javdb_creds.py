"""Test-only JavDB login and isolated module-scope secret store."""
import json
import os
import shutil
from contextlib import contextmanager

import pytest

from core.scrapers import javdb_api, javdb_auth
from core.scrapers.errors import JavdbLoginFailed, SourceBlocked, SourceUnreachable

_LOGIN = None


def load_test_credentials():
    username = os.environ.get("JAVDB_TEST_USERNAME")
    password = os.environ.get("JAVDB_TEST_PASSWORD")
    return (username, password) if username and password else None


def session_login(proxies=None):
    global _LOGIN
    credentials = load_test_credentials()
    if credentials is None:
        pytest.skip("javdb-api: 沒有測試憑證（JAVDB_TEST_USERNAME／JAVDB_TEST_PASSWORD）——App 通道自 2026-11-11 起要登入")
    if _LOGIN is None:
        try:
            _LOGIN = javdb_api.api_login(*credentials, proxies=proxies)
        except JavdbLoginFailed:
            pytest.fail("javdb-api: 測試帳號登入被拒")
        except (SourceBlocked, SourceUnreachable) as exc:
            pytest.skip(f"javdb-api: 登入無法連線（{type(exc).__name__}）")
    return _LOGIN


@contextmanager
def use_test_login(proxies=None):
    token, username = session_login(proxies=proxies)
    javdb_auth.save_login(username, token)
    with javdb_auth.login_scope(True):
        yield token, username


@contextmanager
def isolated_module_secret_store(tmp_path_factory):
    """Mirror isolate_secret_store for fixtures with module lifetime."""
    from core import secret_store
    from core.data_root import LAYOUT_MARKER_NAME

    root = tmp_path_factory.mktemp("javdb_secret_store")
    mp = pytest.MonkeyPatch()
    try:
        mp.setenv("OPENAVER_DATA_DIR", str(root))
        (root / LAYOUT_MARKER_NAME).write_text(
            json.dumps({"version": 1, "complete": True}), encoding="utf-8"
        )
        secret_store.reset_state_for_tests()
        secret_store.prime()
        yield root
    finally:
        secret_store.reset_state_for_tests()
        mp.undo()
        shutil.rmtree(root)
