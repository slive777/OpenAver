# [lint-guard: pytest-justified] 偽裝頁反外洩指紋須驗證實際 HTTP 與 middleware，靜態掃描無法表達。
import json

from fastapi.testclient import TestClient
import core.access_auth as auth
import core.config as config
from web.app import app
from web.vr_listener import VrListenerManager


def test_https_vr_port_only_shows_showcase(tmp_path, monkeypatch, isolate_secret_store):
    path = tmp_path / 'config.json'
    default = tmp_path / 'default.json'
    path.write_text(json.dumps({'general': {'server_mode': True, 'locale': 'zh-TW'}}))
    default.write_text('{}')
    monkeypatch.setattr(config, 'CONFIG_PATH', path)
    monkeypatch.setattr(config, 'CONFIG_DEFAULT_PATH', default)
    monkeypatch.setattr('web.app.load_config', config.load_config)
    monkeypatch.setattr('core.access_auth.get_db_path', lambda: tmp_path / 'access.db')
    auth.reset_state_for_tests()
    auth.ensure_schema()
    monkeypatch.setattr(VrListenerManager, 'port', property(lambda self: 8123))
    vr = TestClient(app, base_url='https://testserver:8123', client=('127.0.0.1', 1234))
    plain = TestClient(app, base_url='http://testserver:8124', client=('127.0.0.1', 1234))
    proxy = TestClient(app, base_url='https://testserver:8124', client=('127.0.0.1', 1234))
    paths = []
    for route in app.routes:
        path = getattr(route, 'path', '')
        if 'GET' not in (getattr(route, 'methods', None) or ()) or '{' in path or path.startswith(('/api', '/static', '/docs/')) or path in ('/connect', '/docs', '/redoc', '/openapi.json'):
            continue
        response = plain.get(path)
        if 'text/html' in response.headers.get('content-type', ''):
            paths.append(path)
    assert paths
    original_paths = {path: plain.get(path).url.path for path in paths}
    for path in paths:
        assert vr.get(path).url.path == '/showcase'
        assert proxy.get(path).url.path == plain.get(path).url.path
    redirect = vr.get('/settings', follow_redirects=False)
    assert redirect.status_code == 302 and redirect.headers['location'] == '/showcase'
    assert vr.get('/showcase').status_code == 200
    monkeypatch.setattr(VrListenerManager, 'port', property(lambda self: None))
    for path in paths:
        assert plain.get(path).url.path == original_paths[path]
    monkeypatch.setattr(VrListenerManager, 'port', property(lambda self: 8123))
    auth.set_auth(True, '1234')
    remote = TestClient(app, base_url='https://testserver:8123', client=('192.168.1.50', 1234), follow_redirects=False)
    for path in paths:
        response = remote.get(path)
        assert 'id="v"' in response.text
        assert 'OpenAver' not in response.text
        assert 'location' not in response.headers
    auth.reset_state_for_tests()
