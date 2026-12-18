import json
from fastapi.testclient import TestClient
import core.access_auth as auth
import core.config as config
from core.i18n import t
from web.app import app
from web.vr_listener import VrListenerManager


def test_T6_vr_page_no_sidebar(tmp_path, monkeypatch, isolate_secret_store):
    path, default = tmp_path / 'config.json', tmp_path / 'default.json'
    path.write_text(json.dumps({'general': {'server_mode': True, 'locale': 'zh-TW'}}))
    default.write_text('{}')
    monkeypatch.setattr(config, 'CONFIG_PATH', path)
    monkeypatch.setattr(config, 'CONFIG_DEFAULT_PATH', default)
    monkeypatch.setattr('web.app.load_config', config.load_config)
    monkeypatch.setattr('core.access_auth.get_db_path', lambda: tmp_path / 'access.db')
    auth.reset_state_for_tests()
    auth.ensure_schema()
    monkeypatch.setattr(VrListenerManager, 'port', property(lambda self: 8123))
    vr = TestClient(app, base_url='https://testserver:8123', client=('127.0.0.1', 1234)).get('/showcase')
    plain = TestClient(app, base_url='http://testserver:8124', client=('127.0.0.1', 1234)).get('/showcase')
    label = t('showcase.state.generate_action', locale='zh-TW')
    assert vr.status_code == plain.status_code == 200
    # [lint-guard: pytest-justified] VR port 與 http 的伺服器端渲染差異（request 決定的 Jinja 分支），lint 無法表達
    assert 'class="sidebar' not in vr.text
    # [lint-guard: pytest-justified] VR port 與 http 的伺服器端渲染差異（request 決定的 Jinja 分支），lint 無法表達
    assert 'offcanvas' not in vr.text.split('<body', 1)[1]
    # [lint-guard: pytest-justified] VR port 與 http 的伺服器端渲染差異（request 決定的 Jinja 分支），lint 無法表達
    assert 'vr-page' in vr.text and 'navbar-search-btn' in vr.text
    # [lint-guard: pytest-justified] VR port 與 http 的伺服器端渲染差異（request 決定的 Jinja 分支），lint 無法表達
    assert label not in vr.text
    # [lint-guard: pytest-justified] VR port 與 http 的伺服器端渲染差異（request 決定的 Jinja 分支），lint 無法表達
    assert 'class="sidebar' in plain.text and label in plain.text
    auth.reset_state_for_tests()
