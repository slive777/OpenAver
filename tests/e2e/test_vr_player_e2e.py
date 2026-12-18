"""真 Chromium 與 IWER 的 VR 播放生命週期。

隔離資料與暫存使用 pytest tmp_path_factory；IWER 從 OPENAVER_IWER_DIR
讀取，預設為 ~/work-tmp/vr-e2e/。
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest
from playwright.sync_api import sync_playwright

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
ROOT = None
URL = ''
IWER = Path(os.environ.get('OPENAVER_IWER_DIR', '~/work-tmp/vr-e2e/')).expanduser() / 'package/build/iwer.js'


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture(scope='module', autouse=True)
def isolated_server(tmp_path_factory):
    global ROOT, URL
    assert shutil.which('ffmpeg'), 'ffmpeg missing'
    if not IWER.is_file():
        pytest.fail('IWER 2.9.2 missing: run npm pack iwer@2.9.2 and extract it into OPENAVER_IWER_DIR (default ~/work-tmp/vr-e2e/)')
    ROOT = tmp_path_factory.mktemp('vr-player-e2e')
    previous_tmpdir = os.environ.get('TMPDIR')
    os.environ['TMPDIR'] = str(ROOT)
    data, library, home = (ROOT / name for name in ('data', 'library', 'home'))
    for directory in (data, library, home):
        directory.mkdir()
    for name in ('a.mp4', 'b.mp4'):
        subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi',
                        '-i', 'testsrc=size=160x90:rate=15', '-t', '3', '-c:v', 'libvpx-vp9',
                        '-pix_fmt', 'yuv420p', '-threads', '1', str(library / name)], check=True)
    (library / 'bad.mp4').write_bytes(os.urandom(2048))
    http_port, vr_port = free_port(), free_port()
    while vr_port == http_port or vr_port in (8000, 8443) or http_port in (8000, 8443):
        http_port, vr_port = free_port(), free_port()
    config = json.loads((REPO / 'web/config.default.json').read_text())
    config['gallery']['directories'] = [{'path': str(library), 'readonly': False, 'output_path': ''}]
    config['general'].update(server_mode=True, vr_mode=True, vr_port=vr_port,
                             auto_check_update=False, tutorial_completed=True)
    for source in config.get('sources', []):
        source['enabled'] = False
    config['metatube']['enabled'] = False
    (data / '.layout.json').write_text('{"version":1,"complete":true}')
    (data / 'config.json').write_text(json.dumps(config, ensure_ascii=False))
    launcher = ROOT / 'server.py'
    launcher.write_text("""import sys
import uvicorn
from web.app import app
from core import source_reachability
from web.vr_listener import vr_listener
async def no_probe(): pass
source_reachability.schedule_reprobe_if_stale = no_probe
if not vr_listener.start(int(sys.argv[2])).running: raise RuntimeError('VR listener failed')
uvicorn.run(app, host='127.0.0.1', port=int(sys.argv[1]), log_level='warning')
""")
    env = {**os.environ, 'HOME': str(home), 'OPENAVER_DATA_DIR': str(data),
           'PYTHONPATH': str(REPO), 'TMPDIR': str(ROOT)}
    log = (ROOT / 'server.log').open('wb')
    process = subprocess.Popen([sys.executable, str(launcher), str(http_port), str(vr_port)],
                               cwd=REPO, env=env, stdout=log, stderr=log)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    http_url = f'http://127.0.0.1:{http_port}'
    URL = f'https://127.0.0.1:{vr_port}/showcase'
    try:
        deadline = time.monotonic() + 30
        while True:
            try:
                with opener.open(http_url + '/showcase', timeout=1):
                    break
            except (OSError, urllib.error.URLError):
                if process.poll() is not None or time.monotonic() >= deadline:
                    pytest.fail('isolated server failed to start; inspect ' + str(ROOT / 'server.log'))
                time.sleep(0.2)
        with opener.open(urllib.request.Request(http_url + '/api/tutorial-completed', method='POST'), timeout=5) as response:
            assert response.status == 200
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        log.close()
        if previous_tmpdir is None:
            os.environ.pop('TMPDIR', None)
        else:
            os.environ['TMPDIR'] = previous_tmpdir


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=['--autoplay-policy=no-user-gesture-required'])
        context = browser.new_context(ignore_https_errors=True)
        context.add_init_script(script=IWER.read_text() + '\nwindow.xrDevice = new IWER.XRDevice(IWER.metaQuest3); window.xrDevice.installRuntime({forceInstall:true});')
        page = context.new_page()
        page.route('**/*', lambda route: route.continue_() if urlsplit(route.request.url).hostname == '127.0.0.1' else route.abort())
        page.goto(URL, wait_until='domcontentloaded')
        page.evaluate("""async () => {
          window.vrModule = await import('/static/js/shared/vr/vr-player.js');
          window.exits = []; window.toasts = []; window.fallbacks = [];
          window.startVr = path => { window.handle = vrModule.playInVr({path, onExit: x => exits.push(x)}, {
            webPlay: path => fallbacks.push(path)
          }); };
        }""")
        yield page
        context.close()
        browser.close()


def path(name):
    return str(ROOT / 'library' / name)


def test_vr_reenter(page):
    video_path = path('a.mp4')
    assert page.evaluate("document.createElement('video').canPlayType('video/mp4; codecs=\"vp09.00.10.08\"')")
    page.evaluate("p => startVr(p)", video_path)
    page.wait_for_function("handle.state().phase === 'playing'", timeout=15000)
    assert page.locator('[data-vr-player]').count() == 1
    assert page.evaluate("document.querySelector('[data-vr-player]').currentTime") > 0
    page.evaluate('handle.exit()')
    assert page.locator('[data-vr-player]').count() == 0
    page.evaluate('p => startVr(p)', video_path)
    page.wait_for_function("handle.state().phase === 'playing'", timeout=15000)
    assert page.locator('[data-vr-player]').count() == 1
    page.evaluate('handle.exit()')
    assert page.locator('[data-vr-player]').count() == 0


def test_vr_media_error(page):
    for name in ('bad.mp4', 'missing.mp4'):
        video_path = path(name)
        page.evaluate("""p => {
          window.errorStart = performance.now(); window.errorFinished = null;
          window.handle = vrModule.playInVr({path: p, onExit: x => { exits.push(x); errorFinished = performance.now(); }}, {

            webPlay: p => fallbacks.push(p)
          });
        }""", video_path)
        page.wait_for_function('errorFinished !== null', timeout=1000)
        assert page.evaluate('errorFinished - errorStart') <= 1000
        assert page.evaluate('exits.at(-1).reason') == 'error'
        assert page.locator('[data-vr-player]').count() == 0
        toast = page.locator('.fluent-toast:visible')
        assert toast.is_visible()
        assert toast.locator('span').inner_text() == page.evaluate("t('showcase.vr_player.fail_media')")
        button = toast.locator('button')
        assert button.inner_text() == page.evaluate("t('showcase.vr.web_fallback')")
        button.click()
        assert page.evaluate('fallbacks.at(-1)') == video_path


def test_vr_visibility_pause(page):
    page.evaluate("""() => {
      window.visibilityEvents = [];
      const original = navigator.xr.requestSession.bind(navigator.xr);
      navigator.xr.requestSession = (...args) => original(...args).then(session => {
        session.addEventListener('visibilitychange', () => visibilityEvents.push(session.visibilityState));
        return session;
      });
    }""")
    page.evaluate('p => startVr(p)', path('a.mp4'))
    page.wait_for_function("handle.state().phase === 'playing'", timeout=15000)
    page.evaluate("xrDevice.updateVisibilityState('hidden')")
    page.wait_for_function("visibilityEvents.includes('hidden')")
    assert page.evaluate("document.querySelector('[data-vr-player]').paused")
    page.evaluate("xrDevice.updateVisibilityState('visible')")
    page.wait_for_function("visibilityEvents.includes('visible')")
    assert page.evaluate("document.querySelector('[data-vr-player]').paused")
    page.evaluate('handle.exit()')


def test_vr_parts_advance(page):
    urls = [f'/api/gallery/video?path={quote(path(name), safe="")}' for name in ('a.mp4', 'b.mp4')]
    page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
        'success': True, 'parts': [{'url': url, 'token': ''} for url in urls], 'index': 0,
    }))
    page.evaluate('p => startVr(p)', path('a.mp4'))
    page.wait_for_function("handle.state().phase === 'playing' && handle.state().partCount === 2", timeout=15000)
    page.evaluate('handle.setSwap(true)')
    page.wait_for_function('handle.state().partIndex === 1', timeout=15000)
    page.wait_for_function("document.querySelector('[data-vr-player]').currentTime > 0.2 && !document.querySelector('[data-vr-player]').paused", timeout=10000)
    assert page.evaluate('handle.state().swap') is True
    page.evaluate('handle.exit()')


@pytest.fixture(scope='module')
def long_video(isolated_server):
    target = ROOT / 'library' / 'long.mp4'
    subprocess.run([
        'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi',
        '-i', 'testsrc=size=160x90:rate=15', '-t', '120', '-c:v', 'libvpx-vp9',
        '-pix_fmt', 'yuv420p', '-threads', '1', '-r', '15', '-g', '30', '-keyint_min', '30',
        str(target),
    ], check=True)
    return target


def test_vr_tray_entry_pose(page, long_video):
    import math
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    data = page.evaluate("""() => ({
      head: handle.probe.head(),
      tray: handle.probe.trayPose(),
      duration: handle.state().time.duration,
    })""")
    head, tray = data['head'], data['tray']
    assert head and tray
    dx = tray['center']['x'] - head['position']['x']
    dy = tray['center']['y'] - head['position']['y']
    dz = tray['center']['z'] - head['position']['z']
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    assert abs(dist - 1.0) <= 0.05, f'dist={dist}'
    inv = 1.0 / dist
    to_tray = (dx * inv, dy * inv, dz * inv)
    hd = (head['dir']['x'], head['dir']['y'], head['dir']['z'])
    dot = hd[0] * to_tray[0] + hd[1] * to_tray[1] + hd[2] * to_tray[2]
    angle_deg = math.degrees(math.acos(max(-1.0, min(1.0, dot))))
    assert abs(angle_deg - 25.0) <= 3.0, f'angle={angle_deg}'
    head_pitch = math.degrees(math.asin(max(-1.0, min(1.0, hd[1]))))
    tray_pitch = math.degrees(math.asin(max(-1.0, min(1.0, to_tray[1]))))
    assert abs((head_pitch - tray_pitch) - 25.0) <= 3.0, f'pitch_delta={head_pitch - tray_pitch}'
    to_head = (-to_tray[0], -to_tray[1], -to_tray[2])
    nd = (tray['normalDir']['x'], tray['normalDir']['y'], tray['normalDir']['z'])
    nlen = math.sqrt(nd[0] ** 2 + nd[1] ** 2 + nd[2] ** 2) or 1.0
    nd = (nd[0] / nlen, nd[1] / nlen, nd[2] / nlen)
    assert nd[0] * to_head[0] + nd[1] * to_head[1] + nd[2] * to_head[2] > 0.99
    assert abs(data['duration'] - 120) <= 1.5
    print(f'tray_dist_m={dist:.4f} tray_angle_deg={angle_deg:.4f}')
    page.evaluate('handle.exit()')
