from unittest.mock import Mock
import pytest
from core import secret_store
from core.scrapers import javdb_api, javdb_auth
from core.scrapers.errors import JavdbAccountBanned, JavdbLoginFailed, SourceBlocked, SourceUnreachable
TOKEN = "fake.jwt.token"
PASSWORD = "fake-password"
URL = "/api/settings/javdb"
@pytest.mark.parametrize("case", ["success", "credentials", "banned", "network", "blocked", "vault",
                                  "blank", "long", "missing", "nonjson", "invalid_token"])
def test_login_failures_collapse(client, isolate_secret_store, monkeypatch, caplog, case):
    calls = []
    def login(username, password, proxies):
        calls.append((username, password, proxies))
        if case in ("credentials", "banned", "network", "blocked"):
            raise {"credentials": JavdbLoginFailed, "network": SourceUnreachable,
                   "blocked": SourceBlocked, "banned": JavdbAccountBanned}[case](PASSWORD + TOKEN)
        return javdb_api.LoginResult("invalid" if case == "invalid_token" else TOKEN, "other")
    monkeypatch.setattr(javdb_api, "api_login", login)
    if case == "vault":
        monkeypatch.setattr(javdb_auth, "save_login", Mock(side_effect=RuntimeError(PASSWORD + TOKEN)))
    body = {"username": "  user  ", "password": PASSWORD}
    body.update({"blank": {"username": "   "}, "long": {"password": PASSWORD * 30}}.get(case, {}))
    if case == "missing":
        del body["password"]
    response = (client.post(URL + "/login", content="not json") if case == "nonjson"
                else client.post(URL + "/login", json=body))
    assert response.status_code == 200
    assert response.json() == ({"success": True, "logged_in": True, "username": "user", "state": "ok"}
                               if case == "success" else {"success": False, "error": "login_banned" if case == "banned" else "login_failed"})
    assert (len(calls) == 1) == (case in {"success", "credentials", "banned", "network", "blocked", "vault", "invalid_token"})
    if calls:
        assert calls[0][:2] == ("user", PASSWORD)
    assert TOKEN not in response.text and PASSWORD not in response.text
    assert TOKEN not in caplog.text and PASSWORD not in caplog.text
def test_logout_offline(client, isolate_secret_store, monkeypatch, caplog):
    javdb_auth.save_login("user", TOKEN)
    before = client.get(URL + "/status")
    assert before.json() == {"logged_in": True, "username": "user", "state": "ok"}
    login = Mock(side_effect=AssertionError("offline"))
    monkeypatch.setattr(javdb_api, "api_login", login)
    logout = client.post(URL + "/logout")
    after = client.get(URL + "/status")
    assert logout.json() == {"success": True, "logged_in": False}
    assert after.json() == {"logged_in": False, "username": "", "state": "ok"}
    assert all(r.status_code == 200 for r in (before, logout, after))
    assert javdb_auth.get_credential() is None
    assert not any(k in secret_store.snapshot() for k in ("javdb.token", "javdb.username", "javdb.state"))
    login.assert_not_called()
    assert all(TOKEN not in r.text and PASSWORD not in r.text for r in (before, logout, after))
    assert TOKEN not in caplog.text and PASSWORD not in caplog.text
