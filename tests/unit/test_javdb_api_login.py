from unittest.mock import MagicMock

import pytest
import requests

from core.scrapers import javdb_api
from core.scrapers.errors import SourceUnreachable


def test_login_request_shape(monkeypatch):
    post = MagicMock(side_effect=requests.exceptions.ConnectionError())
    monkeypatch.setattr(javdb_api.requests, 'post', post)
    with pytest.raises(SourceUnreachable):
        javdb_api.api_login('user', 'pw-SECRET-123')
    args, kwargs = post.call_args
    assert args[0].endswith('/api/v1/sessions')
    assert kwargs['data'] == {**javdb_api._PUBLIC_PARAMS, 'device_uuid': javdb_api._DEVICE_UUID,
                              'username': 'user', 'password': 'pw-SECRET-123'}
    assert {'jdsignature', 'user-agent', 'accept-language'} <= kwargs['headers'].keys()
    assert 'authorization' not in {k.lower() for k in kwargs['headers']}


def test_login_redirect_not_followed(monkeypatch):
    post = MagicMock(return_value=MagicMock(status_code=307, headers={'Location': 'https://example.com'}))
    monkeypatch.setattr(javdb_api.requests, 'post', post)
    with pytest.raises(SourceUnreachable):
        javdb_api.api_login('user', 'pw-SECRET-123')
    assert post.call_count == len(javdb_api._API_HOSTS)
    assert all(call.kwargs['allow_redirects'] is False for call in post.call_args_list)


def test_login_transport_exception_does_not_leak(monkeypatch, caplog):
    secret = 'pw-SECRET-123 aaa.bbb.ccc'
    monkeypatch.setattr(javdb_api.requests, 'post', MagicMock(side_effect=requests.ConnectionError(secret)))
    with pytest.raises(SourceUnreachable) as exc:
        javdb_api.api_login('user', 'pw-SECRET-123')
    assert secret not in str(exc.value)
    assert 'pw-SECRET-123' not in caplog.text and 'aaa.bbb.ccc' not in caplog.text
