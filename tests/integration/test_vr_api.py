import json

import pytest
from fastapi.testclient import TestClient

import core.access_auth as auth
import core.config as config
from web.app import app
from web.vr_listener import VrStatus, vr_listener


@pytest.fixture
def setup_vr(tmp_path, monkeypatch, isolate_secret_store):
    path = tmp_path / 'config.json'
    default = tmp_path / 'default.json'
    default.write_text('{}')
    path.write_text(json.dumps({'general': {'server_mode': True, 'vr_mode': True, 'vr_port': 8123}}))
    monkeypatch.setattr(config, 'CONFIG_PATH', path)
    monkeypatch.setattr(config, 'CONFIG_DEFAULT_PATH', default)
    monkeypatch.setattr('web.app.load_config', config.load_config)
    monkeypatch.setattr('web.routers.config.is_headless_server', lambda: False)
    monkeypatch.setattr('web.routers.config.is_synology', lambda: False)
    monkeypatch.setattr('web.routers.config._reset_translate_service', lambda: None)
    monkeypatch.setattr('web.lan_listener.lan_listener.start', lambda: 8124)
    monkeypatch.setattr('web.lan_listener.lan_listener.stop', lambda: None)
    monkeypatch.setattr('web.lan_listener.get_lan_ip', lambda: None)
    calls = []
    def sync(desired, port=None):
        calls.append((desired, port))
        return VrStatus(desired, port if desired else None, None)
    monkeypatch.setattr(vr_listener, 'sync', sync)
    monkeypatch.setattr(vr_listener, 'status', lambda: VrStatus(False, None, None))
    monkeypatch.setattr('core.access_auth.get_db_path', lambda: tmp_path / 'access.db')
    auth.reset_state_for_tests()
    auth.ensure_schema()
    yield calls
    auth.reset_state_for_tests()


def test_vr_permissions(setup_vr, monkeypatch):
    monkeypatch.setattr('core.platform_info.is_headless_server', lambda: False)
    local = TestClient(app, client=('127.0.0.1', 1234))
    remote = TestClient(app, client=('192.168.1.50', 1234))
    # 新規則：未設密碼時遠端也可改（比照 can_edit_access）
    assert remote.put('/api/vr/mode', json={'enabled': False}).status_code == 200
    assert config.load_config()['general']['vr_mode'] is False
    assert local.put('/api/vr/mode', json={'enabled': 'true'}).status_code == 422
    assert local.post('/api/vr/port').json()['reason'] == 'not_enabled'
    assert local.put('/api/vr/mode', json={'enabled': True}).json()['success']
    monkeypatch.setattr(vr_listener, 'stop', lambda: None)
    chosen = []
    def start(port=None, exclude=None):
        chosen.append(exclude)
        return VrStatus(True, 8126, None)
    monkeypatch.setattr(vr_listener, 'start', start)
    assert local.post('/api/vr/port').json()['success']
    assert chosen == [{8123}]
    assert config.load_config()['general']['vr_port'] == 8126
    config.mutate_config(lambda c: c['general'].update(server_mode=False))
    assert local.put('/api/vr/mode', json={'enabled': True}).status_code == 409
    from starlette.requests import Request
    from web.routers.vr import can_edit_vr
    # 所有形態比照 can_edit_access：設密碼未登入 → 否；登入後 → 是；關掉密碼 → 是
    auth.set_auth(True, '1234')
    scope = {'type': 'http', 'headers': [], 'client': ('192.168.1.50', 1234)}
    assert not can_edit_vr(Request(scope))
    assert remote.put('/api/vr/mode', json={'enabled': False}).status_code == 403
    token = auth.attempt_pin('1234')
    scope['headers'] = [(b'cookie', f'sid={token}'.encode())]
    assert can_edit_vr(Request(scope))
    auth.set_auth(False, '')
    assert can_edit_vr(Request({'type': 'http', 'headers': [], 'client': ('192.168.1.50', 1234)}))


def test_server_mode_off_stops_vr_and_back_restores(setup_vr, monkeypatch):
    monkeypatch.setattr('core.platform_info.is_headless_server', lambda: False)
    vr_listener.autostart()
    assert setup_vr[-1] == (True, 8123)
    config.mutate_config(lambda c: c['general'].update(vr_port=None))
    monkeypatch.setattr(vr_listener, 'sync', lambda desired, port=None: VrStatus(desired, 8125, None))
    vr_listener.autostart()
    assert config.load_config()['general']['vr_port'] == 8125
    config.mutate_config(lambda c: c['general'].update(vr_port=8123))
    monkeypatch.setattr(vr_listener, 'sync', lambda desired, port=None: setup_vr.append((desired, port)) or VrStatus(desired, port if desired else None, None))
    client = TestClient(app, client=('127.0.0.1', 1234))
    assert client.put('/api/config/general/server_mode', json={'value': False}).json()['success']
    assert setup_vr[-1][0] is False
    assert config.load_config()['general']['vr_mode'] is True
    assert client.put('/api/config/general/server_mode', json={'value': True}).json()['success']
    assert setup_vr[-1] == (True, 8123)
    assert client.delete('/api/config').json()['success']
    assert setup_vr[-1][0] is False
    assert config.load_config()['general'].get('vr_mode', False) is False


def test_full_save_preserves_vr_settings(setup_vr):
    client = TestClient(app, client=('127.0.0.1', 1234))
    payload = client.get('/api/config').json()['data']
    payload['general'].update(vr_mode=False, vr_port=None)
    assert client.put('/api/config', json=payload).json()['success']
    general = config.load_config()['general']
    assert general['vr_mode'] is True and general['vr_port'] == 8123
