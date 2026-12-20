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


def _install_vr_hooks(page):
    page.evaluate("""async () => {
      window.vrModule = await import('/static/js/shared/vr/vr-player.js');
      window.exits = []; window.toasts = []; window.fallbacks = [];
      window.startVr = path => { window.handle = vrModule.playInVr({path, onExit: x => exits.push(x)}, {
        webPlay: path => fallbacks.push(path),
        loadThree: window.__loadThree
      }); };
    }""")


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=['--autoplay-policy=no-user-gesture-required'])
        context = browser.new_context(ignore_https_errors=True)
        context.add_init_script(script=IWER.read_text() + '\nwindow.xrDevice = new IWER.XRDevice(IWER.metaQuest3); window.xrDevice.installRuntime({forceInstall:true});')
        page = context.new_page()
        page.route('**/*', lambda route: route.continue_() if urlsplit(route.request.url).hostname == '127.0.0.1' else route.abort())
        page.goto(URL, wait_until='domcontentloaded')
        _install_vr_hooks(page)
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
    page.evaluate("""async () => {
      window.__loadThree = async () => {
        const T = await import('/static/vendor/three/three.module.js');
        window.__canvasTextures = [];
        return {...T, CanvasTexture: class extends T.CanvasTexture {
          constructor(c) { super(c); window.__canvasTextures.push(this); }
        }};
      };
    }""")
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    data = page.evaluate("""() => ({
      head: handle.probe.head(),
      tray: handle.probe.trayPose(),
      duration: handle.state().time.duration,
      canvasTextures: (window.__canvasTextures || []).map(t => t.colorSpace),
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
    assert len(data['canvasTextures']) >= 2, data['canvasTextures']
    assert all(c == 'srgb' for c in data['canvasTextures']), data['canvasTextures']
    print(f'tray_dist_m={dist:.4f} tray_angle_deg={angle_deg:.4f}')
    page.evaluate('handle.exit()')


def _quat_from_to(fx, fy, fz, tx, ty, tz):
    import math
    dot = fx * tx + fy * ty + fz * tz
    if dot > 0.999999:
        return (0.0, 0.0, 0.0, 1.0)
    if dot < -0.999999:
        ax, ay, az = (0.0, 1.0, 0.0) if abs(fx) > 0.9 else (1.0, 0.0, 0.0)
        cx, cy, cz = fy * az - fz * ay, fz * ax - fx * az, fx * ay - fy * ax
        n = math.sqrt(cx * cx + cy * cy + cz * cz) or 1.0
        return (cx / n, cy / n, cz / n, 0.0)
    cx, cy, cz = fy * tz - fz * ty, fz * tx - fx * tz, fx * ty - fy * tx
    w = 1.0 + dot
    n = math.sqrt(cx * cx + cy * cy + cz * cz + w * w) or 1.0
    return (cx / n, cy / n, cz / n, w / n)


def _right_controller_index(page):
    import math
    page.evaluate('() => { xrDevice.controllers.right.quaternion.set(0, 0, 0, 1); }')
    page.evaluate("""async () => {
      for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
    }""")
    dirs = page.evaluate('() => [handle.probe.controller(0)?.dir, handle.probe.controller(1)?.dir]')
    assert dirs[0] and dirs[1], f'probe.controller missing: {dirs}'
    for d in dirs:
        assert abs(d['x']) < 0.02 and abs(d['y']) < 0.02 and abs(d['z'] + 1) < 0.02, (
            f'IWER/three rotation mismatch dir={d}'
        )
    before = page.evaluate('() => [handle.probe.controller(0).origin, handle.probe.controller(1).origin]')
    page.evaluate('() => { xrDevice.controllers.right.position.x += 0.05; }')
    page.wait_for_function("""(before) => {
      const a = handle.probe.controller(0).origin, b = handle.probe.controller(1).origin;
      const d0 = Math.hypot(a.x - before[0].x, a.y - before[0].y, a.z - before[0].z);
      const d1 = Math.hypot(b.x - before[1].x, b.y - before[1].y, b.z - before[1].z);
      return d0 > 0.01 || d1 > 0.01;
    }""", arg=before, timeout=5000)
    after = page.evaluate('() => [handle.probe.controller(0).origin, handle.probe.controller(1).origin]')
    d0 = math.hypot(*(after[0][k] - before[0][k] for k in ('x', 'y', 'z')))
    d1 = math.hypot(*(after[1][k] - before[1][k] for k in ('x', 'y', 'z')))
    page.evaluate('() => { xrDevice.controllers.right.position.x -= 0.05; }')
    page.evaluate("""async () => {
      for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
    }""")
    assert max(d0, d1) > 0.01
    return 0 if d0 > d1 else 1


def _aim_right_at(page, right_index, target):
    pose = page.evaluate(f'() => handle.probe.controller({right_index})')
    assert pose and target
    ox, oy, oz = pose['origin']['x'], pose['origin']['y'], pose['origin']['z']
    dx, dy, dz = target['x'] - ox, target['y'] - oy, target['z'] - oz
    import math
    n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    qx, qy, qz, qw = _quat_from_to(0.0, 0.0, -1.0, dx / n, dy / n, dz / n)
    page.evaluate(
        """([x, y, z, w]) => { xrDevice.controllers.right.quaternion.set(x, y, z, w); }""",
        [qx, qy, qz, qw],
    )


@pytest.mark.parametrize('mode,ids', [
    ('vr3', ['part:0', 'part:1', 'part:2', 'center', 'swap', 'proj180', 'zoom', 'exit', 'bar']),
    ('flat', ['center', 'curve', 'proj180', 'zoom', 'exit', 'bar']),
])
def test_vr_tray_hover_all_buttons(page, long_video, mode, ids):
    if mode == 'vr3':
        url = f'/api/gallery/video?path={quote(str(long_video), safe="")}'
        page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
            'success': True,
            'parts': [{'url': url, 'token': ''} for _ in range(3)],
            'index': 0,
        }))
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    if mode == 'vr3':
        page.wait_for_function('handle.state().partCount === 3', timeout=10000)
        proj = '180'
    else:
        proj = 'flat'
    # parts fetch resets projection from memory; retry until it sticks.
    page.wait_for_function("""(proj) => {
      if (handle.state().projection === proj) return true;
      handle.setProjection(proj);
      return handle.state().projection === proj;
    }""", arg=proj, timeout=15000)
    page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
    page.wait_for_function('handle.state().tray.visible === true', timeout=5000)
    need = 'swap' if mode == 'vr3' else 'curve'
    page.wait_for_function('(id) => handle.probe.trayPoint(id) != null', arg=need, timeout=5000)
    right = _right_controller_index(page)
    seen = []
    for button_id in ids:
        point = page.evaluate('(id) => handle.probe.trayPoint(id)', button_id)
        assert point is not None, f'missing trayPoint for {button_id}'
        _aim_right_at(page, right, point)
        page.wait_for_function(
            '(id) => handle.state().tray.hover === id', arg=button_id, timeout=5000,
        )
        seen.append(page.evaluate('() => handle.state().tray.hover'))
    print(f'hover_ids_{mode}=' + ' '.join(seen))
    for absent in ('star', 'stills', 'similar'):
        assert page.evaluate('(id) => handle.probe.trayPoint(id)', absent) is None, absent
    # 對畫面（不是托盤）扣扳機：先確認暫停→再扣一次播放
    import math
    _aim_right_dir(page, 0.0, math.sin(math.radians(20)), -math.cos(math.radians(20)))
    _wait_frames(page, 3)
    assert page.evaluate('() => handle.state().time.paused') is True
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
    page.evaluate('handle.exit()')

def _aim_right_dir(page, dx, dy, dz):
    import math
    n = math.sqrt(dx * dx + dy * dy + dz * dz) or 1.0
    qx, qy, qz, qw = _quat_from_to(0.0, 0.0, -1.0, dx / n, dy / n, dz / n)
    page.evaluate(
        """([x, y, z, w]) => { xrDevice.controllers.right.quaternion.set(x, y, z, w); }""",
        [qx, qy, qz, qw],
    )


def _trigger(page, value):
    page.evaluate(
        "(v) => xrDevice.controllers.right.updateButtonValue('trigger', v)", value,
    )
    page.evaluate("""async () => {
      for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
    }""")


def _wait_frames(page, n=3):
    page.evaluate(f"""async () => {{
      for (let i = 0; i < {n}; i++) await new Promise(r => requestAnimationFrame(r));
    }}""")


def _dir_yaw_pitch(yaw, pitch):
    import math
    return (-math.sin(yaw) * math.cos(pitch), math.sin(pitch), -math.cos(yaw) * math.cos(pitch))


@pytest.mark.parametrize('proj', ['180', 'flat'])
def test_vr_drag_view_direction(page, long_video, proj):
    import math
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function("""(proj) => {
      if (handle.state().projection === proj) return true;
      handle.setProjection(proj);
      return handle.state().projection === proj;
    }""", arg=proj, timeout=15000)
    page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
    page.wait_for_function('handle.state().time.paused === true', timeout=5000)
    right = _right_controller_index(page)
    assert right in (0, 1)
    pitch0 = math.radians(20)
    _aim_right_dir(page, *_dir_yaw_pitch(0.0, pitch0))
    _wait_frames(page, 3)
    before = page.evaluate('() => ({ view: handle.state().view, paused: handle.state().time.paused })')
    assert before.get('view') is not None, f'missing view: {before}'
    yaw0, tilt0 = before['view']['yaw'], before['view']['tilt']
    paused0 = before['paused']
    _trigger(page, 1)
    hand_yaw = -0.2
    _aim_right_dir(page, *_dir_yaw_pitch(hand_yaw, pitch0))
    page.wait_for_function("""(y0) => {
      const v = handle.state().view; if (!v) return false;
      return Math.abs((v.yaw - y0) - (-0.2)) < 0.03;
    }""", arg=yaw0, timeout=5000)
    mid = page.evaluate('() => handle.state().view')
    dyaw = mid['yaw'] - yaw0
    print(f'drag_yaw_{proj}_before={yaw0} after={mid["yaw"]} dyaw={dyaw}')
    assert abs(dyaw - (-0.2)) <= 0.03, f'dyaw={dyaw}'
    assert -math.sin(dyaw) > 0, f'content should go right, dyaw={dyaw}'
    _aim_right_dir(page, *_dir_yaw_pitch(hand_yaw, pitch0 + 0.2))
    page.wait_for_function("""(t0) => {
      const v = handle.state().view; if (!v) return false;
      return Math.abs((v.tilt - t0) - 0.2) < 0.03;
    }""", arg=tilt0, timeout=5000)
    after = page.evaluate('() => handle.state().view')
    dtilt = after['tilt'] - tilt0
    print(f'drag_tilt_{proj}_before={tilt0} after={after["tilt"]} dtilt={dtilt}')
    assert abs(dtilt - 0.2) <= 0.03, f'dtilt={dtilt}'
    _trigger(page, 0)
    page.wait_for_function('(p) => handle.state().time.paused === p', arg=paused0, timeout=5000)
    assert page.evaluate('() => handle.state().time.paused') is paused0
    page.evaluate('handle.exit()')


def test_vr_scrub_and_mark(page, long_video):
    page.evaluate("""() => {
      const original = navigator.xr.requestSession.bind(navigator.xr);
      navigator.xr.requestSession = (...args) => original(...args).then(session => {
        window.__vrSession = session;
        return session;
      });
    }""")
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      v.pause(); v.currentTime = 40;
    }""")
    page.wait_for_function('handle.state().time.paused === true && Math.abs(handle.state().time.current - 40) < 1', timeout=5000)
    right = _right_controller_index(page)
    bar05 = page.evaluate("() => handle.probe.trayPoint('bar', 0.5)")
    assert bar05 is not None
    _aim_right_at(page, right, bar05)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    page.wait_for_function('() => { const f = handle.state().tray.hoverFrac; return f != null && Math.abs(f - 0.5) < 0.02; }', timeout=5000)
    # aim away → hoverFrac null
    _aim_right_dir(page, 0.0, 1.0, 0.0)
    page.wait_for_function('() => handle.state().tray.hoverFrac === null', timeout=5000)
    bar40 = page.evaluate("() => handle.probe.trayPoint('bar', 40/120)")
    _aim_right_at(page, right, bar40)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=5000)
    bar100 = page.evaluate("() => handle.probe.trayPoint('bar', 100/120)")
    assert bar100 is not None
    away = {'x': bar100['x'], 'y': bar100['y'] + 0.3, 'z': bar100['z']}
    _aim_right_at(page, right, away)
    page.wait_for_function("""() => {
      const s = handle.state().tray.scrub; const h = handle.state().tray.hover;
      return h === null && s && Math.abs(s.frac - 100/120) < 0.04;
    }""", timeout=5000)
    print('scrub_frac=' + page.evaluate('() => JSON.stringify(handle.state().tray.scrub)'))
    _trigger(page, 0)
    page.wait_for_function("""() => {
      const t = handle.state();
      return t.tray.scrub === null && Math.abs(t.time.current - 100) < 2.5 && t.tray.mark != null && Math.abs(t.tray.mark - 40) < 2;
    }""", timeout=5000)
    mark_after_scrub = page.evaluate('() => ({ mark: handle.state().tray.mark, current: handle.state().time.current })')
    print(f'after_scrub={mark_after_scrub}')
    # stick seek should not clear mark
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
    _wait_frames(page, 20)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    page.wait_for_function('() => Math.abs(handle.state().time.current - 100) > 8', timeout=10000)
    assert abs(page.evaluate('() => handle.state().tray.mark') - 40) < 2
    x_cur = page.evaluate('() => handle.state().time.current')
    print(f'after_stick_current={x_cur} mark={page.evaluate("() => handle.state().tray.mark")}')
    page.wait_for_function("() => handle.probe.trayPoint('mark') != null", timeout=5000)
    # 軌道上離記號中心 +35 px 應命中 bar（記號可按範圍縮小後）
    mark_frac = 40 / 120
    bar_near_mark = page.evaluate(
        f"() => handle.probe.trayPoint('bar', {mark_frac} + 35/784)"
    )
    assert bar_near_mark is not None
    _aim_right_at(page, right, bar_near_mark)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    mark_pt = page.evaluate("() => handle.probe.trayPoint('mark')")
    _aim_right_at(page, right, mark_pt)
    page.wait_for_function("() => handle.state().tray.hover === 'mark'", timeout=5000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function(f"""() => {{
      const t = handle.state();
      return Math.abs(t.time.current - 40) < 2 && Math.abs(t.tray.mark - {x_cur}) < 2;
    }}""", timeout=5000)
    print(f'after_mark1_current={page.evaluate("() => handle.state().time.current")} mark={page.evaluate("() => handle.state().tray.mark")}')
    _aim_right_at(page, right, page.evaluate("() => handle.probe.trayPoint('mark')"))
    page.wait_for_function("() => handle.state().tray.hover === 'mark'", timeout=5000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function(f"""() => {{
      const t = handle.state();
      return Math.abs(t.time.current - {x_cur}) < 2 && Math.abs(t.tray.mark - 40) < 2;
    }}""", timeout=5000)
    print(f'after_mark2_current={page.evaluate("() => handle.state().time.current")} mark={page.evaluate("() => handle.state().tray.mark")}')
    # BR1/BR2：推搖桿放開後 400ms 內點進度條；按下前 seekTarget 須仍在（最多重做 3 次）
    race_ready = False
    for attempt in range(3):
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          v.pause(); v.currentTime = 50;
        }""")
        page.wait_for_function(
            'handle.state().time.paused === true && Math.abs(handle.state().time.current - 50) < 1',
            timeout=5000,
        )
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
        _wait_frames(page, 3)
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
        bar70 = page.evaluate("() => handle.probe.trayPoint('bar', 70/120)")
        assert bar70 is not None
        _aim_right_at(page, right, bar70)
        page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=2000)
        seek_target = page.evaluate('() => handle.state().tray.seekTarget')
        print(f'br2_race_attempt={attempt} seekTarget={seek_target}')
        if seek_target is not None:
            race_ready = True
            break
    assert race_ready, 'seekTarget already committed before scrub after 3 attempts'
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=2000)
    _trigger(page, 0)
    page.wait_for_function(
        '() => handle.state().tray.scrub === null && Math.abs(handle.state().time.current - 70) < 2.5',
        timeout=5000,
    )
    page.wait_for_timeout(1000)
    after_race = page.evaluate('() => handle.state().time.current')
    print(f'br1_stick_scrub_race_current={after_race}')
    assert abs(after_race - 70) < 2.5, f'stick accumulate pulled back: current={after_race}'
    # visibility hidden cancels in-progress scrub without committing (stub session
    # visibilityState so IWER does not remove input sources / fire disconnected)
    page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      v.pause(); v.currentTime = 55;
    }""")
    page.wait_for_function(
        'handle.state().time.paused === true && Math.abs(handle.state().time.current - 55) < 1',
        timeout=5000,
    )
    before_vis = page.evaluate('() => ({ current: handle.state().time.current, mark: handle.state().tray.mark })')
    bar_vis = page.evaluate("() => handle.probe.trayPoint('bar', 0.6)")
    assert bar_vis is not None
    _aim_right_at(page, right, bar_vis)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=5000)
    page.evaluate("""() => {
      const s = window.__vrSession;
      Object.defineProperty(s, 'visibilityState', { get: () => 'hidden', configurable: true });
      s.dispatchEvent(new Event('visibilitychange'));
    }""")
    page.wait_for_function('() => handle.state().tray.scrub === null', timeout=5000)
    page.evaluate("""() => {
      const s = window.__vrSession;
      Object.defineProperty(s, 'visibilityState', { get: () => 'visible', configurable: true });
      s.dispatchEvent(new Event('visibilitychange'));
    }""")
    _trigger(page, 0)
    after_vis = page.evaluate('() => ({ current: handle.state().time.current, mark: handle.state().tray.mark })')
    assert abs(after_vis['current'] - before_vis['current']) < 1.5, after_vis
    assert after_vis['mark'] == before_vis['mark'], after_vis
    print(f'visibility_cancel_scrub before={before_vis} after={after_vis}')
    page.evaluate('handle.exit()')


def test_vr_tap_pauses_without_tray(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    import math
    _right_controller_index(page)
    _aim_right_dir(page, 0.0, math.sin(math.radians(20)), -math.cos(math.radians(20)))
    _wait_frames(page, 3)
    view0 = page.evaluate('() => handle.state().view')
    assert view0 is not None, f'missing view: {view0}'
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
    s1 = page.evaluate('() => ({ paused: handle.state().time.paused, tray: handle.state().tray.visible, view: handle.state().view })')
    print(f'tap1={s1}')
    assert s1['paused'] is True and s1['tray'] is True
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
    s2 = page.evaluate('() => ({ paused: handle.state().time.paused, tray: handle.state().tray.visible, view: handle.state().view })')
    print(f'tap2={s2}')
    assert s2['paused'] is False and s2['tray'] is True
    assert abs(s2['view']['yaw'] - view0['yaw']) < 0.02 and abs(s2['view']['tilt'] - view0['tilt']) < 0.02
    page.evaluate('handle.exit()')


def _press_button(page, hand, name, value):
    page.evaluate(
        "([hand, name, value]) => xrDevice.controllers[hand].updateButtonValue(name, value)",
        [hand, name, value],
    )
    _wait_frames(page, 3)


@pytest.mark.parametrize('hand,btn,key', [
    ('right', 'b-button', 'B'),
    ('left', 'y-button', 'Y'),
], ids=['right', 'left'])
def test_vr_b_tap_hold_exit(page, long_video, hand, btn, key):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().phase === "playing"', timeout=20000)
    page.evaluate('() => { window.exits = []; }')
    _press_button(page, hand, btn, 1)
    _press_button(page, hand, btn, 0)
    page.wait_for_function('() => handle.state().hud && handle.state().hud.mode === "exit"', timeout=5000)
    text = page.evaluate('() => handle.state().hud.text')
    print(f'b_tap_{hand}_text={text}')
    assert key in text
    assert '退出播放' in text
    assert page.evaluate('() => exits.length') == 0
    page.wait_for_function('() => handle.state().hud.mode === null', timeout=5000)
    _press_button(page, hand, btn, 1)
    page.wait_for_function('() => exits.length === 1', timeout=3000)
    exits = page.evaluate('() => exits')
    print(f'b_hold_{hand}_exits={exits}')
    assert exits == [{'reason': 'user'}]
    assert page.locator('[data-vr-player]').count() == 0
    assert errors == [], errors


def test_vr_stick_hud_and_bar(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('handle.state().time.paused === false', timeout=5000)
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
    page.wait_for_function('() => { const h = handle.state().hud; return h && h.text && h.text.includes("+10 秒 →"); }', timeout=5000)
    hud1 = page.evaluate('() => handle.state().hud')
    print(f'stick_hud_closed={hud1}')
    cur = page.evaluate('() => handle.state().time.current')
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)
    page.wait_for_function(
        f'() => {{ const t = handle.state().tray.seekTarget; return t != null && Math.abs(t - ({cur} + 10)) < 2; }}',
        timeout=5000,
    )
    st = page.evaluate('() => ({ seekTarget: handle.state().tray.seekTarget, current: handle.state().time.current })')
    print(f'stick_bar_open={st}')
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    page.wait_for_function('() => handle.state().tray.seekTarget === null', timeout=5000)
    page.wait_for_function(f'() => Math.abs(handle.state().time.current - ({cur} + 10)) < 3 || handle.state().time.current > {cur} + 5', timeout=10000)
    after = page.evaluate('() => ({ seekTarget: handle.state().tray.seekTarget, current: handle.state().time.current, hud: handle.state().hud })')
    print(f'stick_after_release={after}')
    assert after['seekTarget'] is None
    assert after['current'] > cur + 5
    page.evaluate('handle.exit()')


def _enter_vr_projection(page, long_video):
    """進場後鎖住 180°（parts fetch 可能覆寫 projection，沿用 vertical_noop 的 hold）。"""
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function("""() => {
      if (handle.state().projection !== '180') {
        handle.setProjection('180');
        window.__projHold = null;
        return false;
      }
      if (window.__projHold == null) window.__projHold = performance.now();
      return performance.now() - window.__projHold > 1500;
    }""", timeout=20000)
    assert page.evaluate('() => handle.state().vr') is True


def test_vr_zoom_vr_memory(page, long_video):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    _enter_vr_projection(page, long_video)
    before = page.evaluate('() => ({ Z: handle.state().view.Z, W: handle.state().view.W, tilt: handle.state().view.tilt })')
    print(f'vr_zoom_before={before}')
    assert before['Z'] == pytest.approx(1)
    assert before['W'] == pytest.approx(10 / 3)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, -1)")
    page.wait_for_function('() => handle.state().view.Z > 1', timeout=10000)
    z_up = page.evaluate('() => handle.state().view.Z')
    print(f'vr_zoom_up_Z={z_up}')
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    released = page.evaluate('() => handle.state().view.Z')
    stored = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'vr_zoom_released={released} stored={stored}')
    assert stored is not None
    assert json.loads(stored)['Z'] == pytest.approx(released)
    # 每幀重設軸值（IWER 搖桿會回彈）直到夾到頂／底
    page.wait_for_function("""() => {
      xrDevice.controllers.left.updateAxes('thumbstick', 0, -1);
      return handle.state().view.Z >= 1.5;
    }""", polling=16, timeout=30000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    assert page.evaluate('() => handle.state().view.Z') == pytest.approx(1.5)
    page.wait_for_function("""() => {
      xrDevice.controllers.left.updateAxes('thumbstick', 0, 1);
      return handle.state().view.Z <= 0.7;
    }""", polling=16, timeout=30000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    after_clamp = page.evaluate('() => ({ Z: handle.state().view.Z, W: handle.state().view.W, tilt: handle.state().view.tilt })')
    print(f'vr_zoom_clamp={after_clamp}')
    assert after_clamp['Z'] == pytest.approx(0.7)
    assert after_clamp['W'] == pytest.approx(before['W'])
    assert after_clamp['tilt'] == pytest.approx(before['tilt'])
    page.evaluate('() => handle.setSwap(true)')
    _wait_frames(page, 5)
    assert page.evaluate('() => handle.state().swap') is True
    assert page.evaluate('() => handle.state().view.Z') == pytest.approx(0.7)
    page.evaluate('handle.exit()')
    page.wait_for_function('() => document.querySelector("[data-vr-player]") === null', timeout=5000)
    _enter_vr_projection(page, long_video)
    again = page.evaluate('() => ({ Z: handle.state().view.Z, W: handle.state().view.W, vr: handle.state().vr })')
    print(f'vr_zoom_reenter={again}')
    assert again['vr'] is True
    assert again['Z'] == pytest.approx(0.7)
    assert again['W'] == pytest.approx(before['W'])
    assert errors == [], errors
    page.evaluate('handle.exit()')


def test_vr_auto_recenter(page, long_video):
    page.evaluate("""p => {
      window.exits = []; window.fallbacks = [];
      window.handle = vrModule.playInVr(
        {path: p, onExit: x => exits.push(x)},
        {webPlay: p => fallbacks.push(p), recenterFrames: 90}
      );
    }""", str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.evaluate("""() => {
      const half = Math.sin(0.4), c = Math.cos(0.4);
      xrDevice.quaternion.set(0, half, 0, c);
    }""")
    _wait_frames(page, 5)
    head = page.evaluate('() => handle.probe.head()')
    print(f'auto_recenter_head={head}')
    assert abs(head['yaw']) > 0.5, f'head yaw not rotated: {head}'
    page.wait_for_function("""() => {
      const v = handle.state().view, h = handle.probe.head();
      return v && h && Math.abs(v.yaw - h.yaw) < 0.05;
    }""", timeout=15000)
    after = page.evaluate('() => ({ view: handle.state().view, head: handle.probe.head() })')
    print(f'auto_recenter_after={after}')
    assert abs(after['view']['yaw'] - after['head']['yaw']) < 0.05
    page.evaluate('handle.exit()')


def test_vr_tray_title_number(page):
    """parts 回 number 時托盤右側顯示番號，換段後仍不變。"""
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    urls = [f'/api/gallery/video?path={quote(path(name), safe="")}' for name in ('a.mp4', 'b.mp4')]
    page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
        'success': True,
        'parts': [{'url': url, 'token': ''} for url in urls],
        'index': 0,
        'number': 'ABC-123',
    }))
    page.evaluate('p => startVr(p)', path('a.mp4'))
    page.wait_for_function("handle.state().phase === 'playing' && handle.state().partCount === 2", timeout=15000)
    page.wait_for_function("() => handle.state().tray && handle.state().tray.title === 'ABC-123'", timeout=10000)
    before = page.evaluate("() => handle.state().tray.title")
    print(f'tray_title_before={before}')
    page.wait_for_function('handle.state().partIndex === 1', timeout=15000)
    after = page.evaluate("() => handle.state().tray.title")
    print(f'tray_title_after={after}')
    assert before == 'ABC-123' and after == 'ABC-123'
    assert errors == []
    page.evaluate('handle.exit()')


def _install_tray_canvas_hook(page):
    page.evaluate("""() => {
      window.__trayCanvas = null;
      if (window.__trayCreateWrapped) return;
      window.__trayCreateWrapped = true;
      const orig = document.createElement.bind(document);
      document.createElement = function(tag, ...rest) {
        const el = orig(tag, ...rest);
        if (String(tag).toLowerCase() === 'canvas') {
          queueMicrotask(() => {
            if (!window.__trayCanvas && el.width === 1523 && el.height === 448) {
              window.__trayCanvas = el;
            }
          });
        }
        return el;
      };
    }""")


def _set_projection(page, proj):
    page.wait_for_function("""(proj) => {
      if (handle.state().projection === proj) return true;
      handle.setProjection(proj);
      return handle.state().projection === proj;
    }""", arg=proj, timeout=15000)


def _set_paused(page, paused):
    if paused:
        page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
        page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
    else:
        page.evaluate("() => document.querySelector('[data-vr-player]').play()")
        page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)


def _ensure_tray_visible(page):
    if page.evaluate('() => handle.state().tray && handle.state().tray.visible') is True:
        return
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)


# --- TASK-224b-T6a：換片（預檢與 <video> 本體同 URL，只能用 Range 分流）---
# 實測 Chromium：預檢 Range=='bytes=0-0'；<video> 本體 Range=='bytes=0-'（或其他非 0-0）。
# 延遲＝把 route 存進清單、測試主動 route.continue_()；不可在 handler 裡 sleep。


def _start_vr_switch(page, video_path, switch_timeout_ms=20000, notice_ms=4000):
    page.evaluate(
        """([p, ms, nms]) => {
          window.exits = []; window.fallbacks = []; window.framenavs = 0;
          window.handle = vrModule.playInVr({path: p, onExit: x => exits.push(x)}, {
            webPlay: path => fallbacks.push(path),
            loadThree: window.__loadThree,
            switchTimeoutMs: ms,
            noticeMs: nms,
          });
        }""",
        [str(video_path), switch_timeout_ms, notice_ms],
    )
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)


def _b_path_token(b_path):
    return quote(str(b_path), safe='')


def _install_switch_routes(page, b_path, *, delay_preflight=True, delay_body=True):
    """單一 video handler 內以 Range=='bytes=0-0' 分流；parts 對 B 回 mock work。"""
    token = _b_path_token(b_path)
    ctl = {
        'delay_preflight': delay_preflight,
        'delay_body': delay_body,
        'pending_preflight': [],
        'pending_body': [],
    }

    def is_b_video(url):
        return (
            '/api/gallery/video?' in url
            and '/parts' not in url
            and '/keyframes' not in url
            and token in url
        )

    def on_video(route):
        url = route.request.url
        if not is_b_video(url):
            route.continue_()
            return
        rng = route.request.all_headers().get('range')
        if rng == 'bytes=0-0':
            if ctl['delay_preflight']:
                ctl['pending_preflight'].append(route)
            else:
                route.continue_()
            return
        if ctl['delay_body']:
            ctl['pending_body'].append(route)
        else:
            route.continue_()

    def on_parts(route):
        url = route.request.url
        if token in url:
            route.fulfill(json={
                'success': True,
                'parts': [{'url': f'/api/gallery/video?path={token}', 'token': ''}],
                'index': 0,
                'video_id': 4242,
                'user_rating': 0,
                'stills': ['/still-b.jpg'],
                'number': 'B-001',
            })
        else:
            route.continue_()

    page.route(lambda url: is_b_video(url), on_video)
    page.route(lambda url: '/api/gallery/video/parts' in url, on_parts)
    return ctl


def _release_all(routes):
    for route in list(routes):
        try:
            route.continue_()
        except Exception:
            pass
    routes.clear()


def _release_gate(ctl, which):
    """Stop delaying and flush held routes for preflight or body."""
    key_delay = 'delay_preflight' if which == 'preflight' else 'delay_body'
    key_pending = 'pending_preflight' if which == 'preflight' else 'pending_body'
    ctl[key_delay] = False
    _release_all(ctl[key_pending])


def test_vr_switch_stages(page, long_video):
    """①延遲預檢 checking ②放行預檢延遲本體 loading＋INV-W3a ③放行本體 commit＋INV-W4。"""
    b = path('b.mp4')
    ctl = _install_switch_routes(page, b)
    try:
        _start_vr_switch(page, long_video)
        before = page.evaluate("""() => {
          const s = handle.state();
          return {
            path: s.path, partCount: s.partCount, partIndex: s.partIndex, keys: s.keys,
            swap: s.swap, projection: s.projection, mark: s.tray && s.tray.mark,
            workId: s.work && s.work.video_id, title: s.tray && s.tray.title, vr: s.vr,
            builds: s.builds, meshIds: handle.probe.meshIds(),
            time: s.time.current, view: s.view,
          };
        }""")
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function('() => handle.state().switch.phase === "checking"', timeout=5000)
        t0 = page.evaluate('() => handle.state().time.current')
        _wait_frames(page, 30)
        checking = page.evaluate("""() => {
          const s = handle.state();
          return {
            phase: s.switch.phase, title: s.tray && s.tray.title,
            workId: s.work && s.work.video_id, time: s.time.current,
            builds: s.builds, meshIds: handle.probe.meshIds(), path: s.path,
          };
        }""")
        assert checking['phase'] == 'checking', checking
        assert checking['title'] == before['title']
        assert checking['workId'] == before['workId']
        assert checking['path'] == before['path']
        assert checking['time'] > t0, (t0, checking['time'])
        assert checking['builds'] == before['builds']
        assert checking['meshIds'] == before['meshIds']

        assert ctl['pending_preflight'], 'preflight route should be held'
        _release_gate(ctl, 'preflight')
        page.wait_for_function("() => handle.state().switch.phase === 'loading'", timeout=10000)
        _wait_frames(page, 30)
        loading = page.evaluate("""() => {
          const s = handle.state();
          return {
            phase: s.switch.phase, path: s.path, partCount: s.partCount, partIndex: s.partIndex,
            keys: s.keys, swap: s.swap, projection: s.projection,
            mark: s.tray && s.tray.mark, workId: s.work && s.work.video_id,
            title: s.tray && s.tray.title, vr: s.vr, frozen: s.feed && s.feed.frozen,
            builds: s.builds, meshIds: handle.probe.meshIds(),
          };
        }""")
        assert loading['phase'] == 'loading', loading
        assert loading['path'] == before['path']
        assert loading['partCount'] == before['partCount']
        assert loading['partIndex'] == before['partIndex']
        assert loading['keys'] == before['keys']
        assert loading['swap'] == before['swap']
        assert loading['projection'] == before['projection']
        assert loading['mark'] == before['mark']
        assert loading['workId'] == before['workId']
        assert loading['title'] == before['title']
        assert loading['vr'] == before['vr']
        assert loading['frozen'] is True
        assert loading['builds'] == before['builds']
        assert loading['meshIds'] == before['meshIds']

        assert ctl['pending_body'], 'body route should be held'
        _release_gate(ctl, 'body')
        page.wait_for_function(
            "() => handle.state().switch.phase === 'idle' && String(handle.state().path).endsWith('b.mp4')",
            timeout=20000,
        )
        after = page.evaluate("""() => {
          const s = handle.state();
          return {
            phase: s.switch.phase, path: s.path, title: s.tray && s.tray.title,
            mark: s.tray && s.tray.mark, workId: s.work && s.work.video_id,
            partIndex: s.partIndex, from: s.switch.from, frozen: s.feed && s.feed.frozen,
            muted: document.querySelector('[data-vr-player]').muted,
            builds: s.builds, meshIds: handle.probe.meshIds(), view: s.view,
          };
        }""")
        assert after['phase'] == 'idle', after
        assert str(after['path']).endswith('b.mp4'), after['path']
        assert after['title'] == 'B-001', after['title']
        assert after['mark'] is None
        assert after['workId'] == 4242
        assert after['partIndex'] == 0
        assert after['from'] is None
        assert after['frozen'] is False
        assert after['muted'] is False
        assert after['builds'] == before['builds'] + 1, (before['builds'], after['builds'])
        assert after['meshIds'] != before['meshIds']
        assert after['view']['curve'] == before['view']['curve']
        assert after['view']['W'] == before['view']['W']
        assert after['view']['Z'] == before['view']['Z']
    finally:
        _release_gate(ctl, 'preflight')
        _release_gate(ctl, 'body')
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_switch_exit_after_commit(page, long_video):
    """INV-R1：commit 後按住 B 退出；loading 中按住 B 也能退出。"""
    b = path('b.mp4')
    ctl = _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
    try:
        _start_vr_switch(page, long_video)
        page.evaluate('() => { window.exits = []; window.fallbacks = []; window.framenavs = 0; }')
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function(
            "() => handle.state().switch.phase === 'idle' && String(handle.state().path).endsWith('b.mp4')",
            timeout=20000,
        )
        page.on('framenavigated', lambda _f: page.evaluate('() => { window.framenavs = (window.framenavs||0)+1; }'))
        _press_button(page, 'right', 'b-button', 1)
        page.wait_for_function('() => exits.length >= 1', timeout=10000)
        _press_button(page, 'right', 'b-button', 0)
        assert page.evaluate('() => exits') == [{'reason': 'user'}]
        assert page.locator('[data-vr-player]').count() == 0
        assert page.evaluate('() => fallbacks') == []
        assert page.evaluate('() => window.framenavs || 0') == 0
    finally:
        _release_gate(ctl, 'preflight')
        _release_gate(ctl, 'body')

    ctl2 = _install_switch_routes(page, b, delay_preflight=False, delay_body=True)
    try:
        _start_vr_switch(page, long_video)
        page.evaluate('() => { window.exits = []; }')
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function("() => handle.state().switch.phase === 'loading'", timeout=10000)
        _press_button(page, 'right', 'b-button', 1)
        page.wait_for_function('() => exits.length >= 1', timeout=10000)
        _press_button(page, 'right', 'b-button', 0)
        assert page.evaluate('() => exits.at(-1).reason') == 'user'
        assert page.locator('[data-vr-player]').count() == 0
    finally:
        _release_gate(ctl2, 'preflight')
        _release_gate(ctl2, 'body')


def _install_b_two_parts_bad_second(page, b_path, bad_path):
    """B 的 parts mock 兩段，第二段指向 bad.mp4（W3c）；不改既有 _install_switch_routes。"""
    b_token = _b_path_token(b_path)
    bad_token = quote(str(bad_path), safe='')

    def on_parts(route):
        if b_token in route.request.url:
            route.fulfill(json={
                'success': True,
                'parts': [
                    {'url': f'/api/gallery/video?path={b_token}', 'token': ''},
                    {'url': f'/api/gallery/video?path={bad_token}', 'token': ''},
                ],
                'index': 0,
                'video_id': 4242,
                'user_rating': 0,
                'stills': ['/still-b.jpg'],
                'number': 'B-001',
            })
        else:
            route.continue_()

    page.route(lambda url: '/api/gallery/video/parts' in url, on_parts)
    return b_token


# ── TASK-224b-T7：托盤星鈕精選 ──────────────────────────────────────────

def _install_user_rating_route(page, *, delay=False, response=None, status=200):
    """一律 fulfill，禁止 continue；記錄 method／body，結尾對帳 handled。"""
    ctl = {
        'received': [],
        'handled': 0,
        'delay': delay,
        'pending': [],
        'response': response if response is not None else {'success': True, 'results': [{'ok': True}]},
        'status': status,
    }

    def on_rating(route):
        req = route.request
        body = {}
        try:
            body = json.loads(req.post_data or '{}')
        except Exception:
            body = {}
        ctl['received'].append({'method': req.method, 'body': body, 'url': req.url})
        if ctl['delay']:
            ctl['pending'].append(route)
            return
        route.fulfill(status=ctl['status'], json=ctl['response'])
        ctl['handled'] += 1

    page.route('**/api/user-rating**', on_rating)
    return ctl


def _release_rating_gate(ctl):
    ctl['delay'] = False
    for route in list(ctl['pending']):
        try:
            route.fulfill(status=ctl['status'], json=ctl['response'])
            ctl['handled'] += 1
        except Exception:
            pass
    ctl['pending'].clear()


def _assert_rating_accounted(ctl):
    assert len(ctl['received']) == ctl['handled'], (
        f"user-rating received={len(ctl['received'])} handled={ctl['handled']} bodies={[r['body'] for r in ctl['received']]}"
    )


def _install_pick_parts(page, video_path, *, video_id=7, user_rating=0, stills=None, number='A-001'):
    token = quote(str(video_path), safe='')
    payload = {
        'success': True,
        'parts': [{'url': f'/api/gallery/video?path={token}', 'token': ''}],
        'index': 0,
        'user_rating': user_rating,
        'stills': [] if stills is None else stills,
        'number': number,
    }
    if video_id is not None:
        payload['video_id'] = video_id

    def on_parts(route):
        if token in route.request.url:
            route.fulfill(json=payload)
        else:
            route.fallback()

    page.route('**/api/gallery/video/parts?*', on_parts)


def _count_gold_pixels(page):
    """全畫布數金色像素（R 高、B 低）；托盤其餘無彩色。"""
    return page.evaluate("""() => {
      const c = window.__trayCanvas;
      if (!c) return -1;
      const { data } = c.getContext('2d').getImageData(0, 0, c.width, c.height);
      let n = 0;
      for (let i = 0; i < data.length; i += 4) {
        const r = data[i], g = data[i + 1], b = data[i + 2], a = data[i + 3];
        if (a > 180 && r > 200 && g > 140 && b < 130) n++;
      }
      return n;
    }""")


def _start_vr_pick(page, video_path, notice_ms=4000, parts=None):
    parts = parts or {}
    _install_pick_parts(page, video_path, **parts)
    page.evaluate(
        """([p, nms]) => {
          window.exits = []; window.fallbacks = []; window.picks = [];
          window.handle = vrModule.playInVr({
            path: p,
            onExit: x => exits.push(x),
            onPick: p => picks.push(p),
          }, {
            webPlay: path => fallbacks.push(path),
            loadThree: window.__loadThree,
            noticeMs: nms,
          });
        }""",
        [str(video_path), notice_ms],
    )
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)


def _click_tray_star(page):
    page.wait_for_function("() => handle.probe.trayPoint('star') != null", timeout=8000)
    right = _right_controller_index(page)
    pt = page.evaluate("() => handle.probe.trayPoint('star')")
    assert pt is not None
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    pt = page.evaluate("() => handle.probe.trayPoint('star')")
    assert pt is not None, 'star layout shifted; re-aim required'
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


def test_vr_pick_add_and_remove(page, long_video):
    rating = _install_user_rating_route(page)
    _install_tray_canvas_hook(page)
    try:
        _start_vr_pick(page, long_video, parts={'video_id': 7, 'user_rating': 0})
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        assert page.evaluate("() => handle.probe.trayPoint('star')") is not None
        assert _count_gold_pixels(page) == 0
        a = str(long_video)
        _click_tray_star(page)
        page.wait_for_function('() => window.picks.length === 1', timeout=5000)
        assert len(rating['received']) == 1
        assert rating['received'][0]['body'] == {'file_path': a, 'tier': 'gold'}
        work = page.evaluate('() => handle.state().work')
        assert work['user_rating'] == 3 and work['justGold'] is True
        page.wait_for_function('() => handle.state().work.justGold === true', timeout=3000)
        _wait_frames(page, 5)
        assert _count_gold_pixels(page) > 0
        assert page.evaluate('() => picks') == [{'path': a, 'value': 3}]

        _click_tray_star(page)
        page.wait_for_function('() => window.picks.length === 2', timeout=5000)
        assert rating['received'][1]['body'] == {'file_path': a, 'tier': 'none'}
        _wait_frames(page, 5)
        assert _count_gold_pixels(page) == 0
        assert page.evaluate('() => picks[1]') == {'path': a, 'value': 0}
    finally:
        _release_rating_gate(rating)
        _assert_rating_accounted(rating)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


# ── TASK-224b-T10：相似片牆 ─────────────────────────────────────────────
# e2e 斷言多於產品碼：卡上允許（ledger 移交＋清單 1–8）；理由見 TASK-224b-T10。

import struct
import zlib


def _png_bytes(w, h, rgb=(80, 120, 200)):
    """最小 RGBA PNG（stdlib；不下載、不入 repo）。"""
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    r, g, b = rgb
    row = b'\x00' + bytes([r, g, b, 255]) * w
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
        + chunk(b'IDAT', zlib.compress(row * h, 9))
        + chunk(b'IEND', b'')
    )


def _similar_fake_items(long_video, *, n=12):
    """12 筆假資料：評分 0–3、path 含好片／bad／missing；封面走本機 route PNG。"""
    good = str(long_video)
    bad = path('bad.mp4')
    missing = '/no/such/similar.mp4'
    items = []
    for i in range(n):
        if i == 3:
            p = str(path('b.mp4'))
            vid = 4242
        elif i == 4:
            p, vid = bad, 9004
        elif i == 5:
            p, vid = missing, 9005
        else:
            p, vid = good if i != 2 else str(path('a.mp4')), 1000 + i
        if i == 0:
            actresses = ['唯', '葵', '奈']
        elif i == 1:
            actresses = []
        else:
            actresses = ['A']
        items.append({
            'video_id': vid,
            'path': p,
            'number': f'N-{i}',
            'title': f'T{i}',
            'cover_url': f'/t10-cover/vr/{i}.png',
            'cover_full_url': f'/t10-cover/flat/{i}.png',
            'actresses': actresses,
            'user_rating': i % 4,
            'is_vr': True,
        })
    return items


def _install_similar_routes(page, long_video, *, delay=False, status=200, body=None, video_parts=None):
    """similar-covers／封面 PNG／parts 一律 fulfill；禁 continue_/fallback。"""
    items = body if body is not None else _similar_fake_items(long_video)
    vr_png = _png_bytes(400, 300)
    flat_png = _png_bytes(800, 538)
    ctl = {
        'similar_received': [], 'similar_handled': 0,
        'cover_received': [], 'cover_handled': 0,
        'parts_received': [], 'parts_handled': 0,
        'delay': delay, 'pending': [], 'status': status, 'items': items,
        'parts': video_parts or {},
    }

    def on_similar(route):
        ctl['similar_received'].append(route.request.url)
        if ctl['delay']:
            ctl['pending'].append(route)
            return
        if ctl['status'] >= 400:
            route.fulfill(status=ctl['status'], body='err')
        else:
            route.fulfill(json={'results': ctl['items']})
        ctl['similar_handled'] += 1

    def on_cover(route):
        ctl['cover_received'].append(route.request.url)
        url = route.request.url
        blob = flat_png if '/flat/' in url else vr_png
        route.fulfill(status=200, content_type='image/png', body=blob)
        ctl['cover_handled'] += 1

    def on_parts(route):
        ctl['parts_received'].append(route.request.url)
        url = route.request.url
        # 依 path token 決定 video_id／number
        payload = {
            'success': True,
            'parts': [{'url': f"/api/gallery/video?path={quote(str(long_video), safe='')}", 'token': ''}],
            'index': 0,
            'video_id': 7,
            'user_rating': 0,
            'stills': [],
            'number': 'A-001',
        }
        b_token = quote(path('b.mp4'), safe='')
        a_token = quote(path('a.mp4'), safe='')
        if b_token in url:
            payload.update({
                'parts': [{'url': f'/api/gallery/video?path={b_token}', 'token': ''}],
                'video_id': 4242, 'number': 'B-001', 'stills': ['/still-b.jpg'],
            })
        elif a_token in url and quote(str(long_video), safe='') not in url:
            payload.update({
                'parts': [{'url': f'/api/gallery/video?path={a_token}', 'token': ''}],
                'video_id': 1002, 'number': 'A-ONLY',
            })
        for k, v in ctl['parts'].items():
            payload[k] = v
        route.fulfill(json=payload)
        ctl['parts_handled'] += 1

    # 後註冊先匹配；parts 必須在 similar 之前註冊（similar 最後＝優先）
    page.route(lambda url: '/api/gallery/video/parts' in url, on_parts)
    page.route(lambda url: 't10-cover' in url, on_cover)
    page.route(lambda url: 'similar-covers' in url, on_similar)
    return ctl


def _assert_similar_accounted(ctl):
    assert len(ctl['similar_received']) == ctl['similar_handled'], (
        f"similar recv={len(ctl['similar_received'])} handled={ctl['similar_handled']}"
    )
    assert len(ctl['cover_received']) == ctl['cover_handled']
    assert len(ctl['parts_received']) == ctl['parts_handled']


def _wait_similar_maps(page, n=12):
    page.wait_for_function("""(n) => Array.from({ length: n }, (_, i) => {
      const c = handle.probe.wallCard(`sim:${i}`);
      return c && c.map && c.map.image && c.map.image.w > 0;
    }).every(Boolean)""", arg=n, timeout=20000)


def _start_vr_similar(page, video_path, *, notice_ms=4000, switch_timeout_ms=20000):
    page.evaluate(
        """([p, nms, sms]) => {
          window.exits = []; window.fallbacks = []; window.picks = [];
          window.handle = vrModule.playInVr({
            path: p,
            onExit: x => exits.push(x),
            onPick: p => picks.push(p),
          }, {
            webPlay: path => fallbacks.push(path),
            loadThree: window.__loadThree,
            noticeMs: nms,
            switchTimeoutMs: sms,
          });
        }""",
        [str(video_path), notice_ms, switch_timeout_ms],
    )
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)
    page.wait_for_function('() => handle.state().work && handle.state().work.video_id != null', timeout=10000)


def _click_tray_id(page, button_id):
    page.wait_for_function('(id) => handle.probe.trayPoint(id) != null', arg=button_id, timeout=8000)
    right = _right_controller_index(page)
    pt = page.evaluate('(id) => handle.probe.trayPoint(id)', button_id)
    assert pt is not None
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    pt = page.evaluate('(id) => handle.probe.trayPoint(id)', button_id)
    assert pt is not None, f'{button_id} layout shifted'
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


def _click_wall_card(page, card_id):
    page.wait_for_function('(id) => handle.probe.wallCardPoint(id) != null', arg=card_id, timeout=15000)
    right = _right_controller_index(page)
    pt = page.evaluate('(id) => handle.probe.wallCardPoint(id)', card_id)
    assert pt is not None, card_id
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    pt = page.evaluate('(id) => handle.probe.wallCardPoint(id)', card_id)
    assert pt is not None, f'{card_id} shifted'
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


def _open_similar_wall(page, ctl=None):
    _ensure_tray_visible(page)
    assert page.evaluate("() => handle.probe.trayPoint('similar')") is not None, 'similar button missing'
    _click_tray_id(page, 'similar')
    try:
        page.wait_for_function("() => handle.state().wall.open === 'similar'", timeout=15000)
    except Exception:
        snap = page.evaluate("""() => ({
          wall: handle.state().wall, notice: handle.state().notice, work: handle.state().work,
          tray: handle.state().tray.visible, hover: handle.state().tray.hover,
          vr: handle.state().vr, path: handle.state().path,
        })""")
        extra = ''
        if ctl is not None:
            extra = f" similar_recv={ctl['similar_received']} handled={ctl['similar_handled']}"
        raise AssertionError(f'similar wall did not open: {snap}{extra}') from None


def test_vr_similar_pick_switch_and_fail(page, long_video):
    """e2e 4–5：真牆點第 3 張換片；壞片／missing 牆仍開；restoring 再點；W3c 再開。"""
    ctl = _install_similar_routes(page, long_video)
    items = ctl['items']
    try:
        _start_vr_similar(page, long_video)
        _set_projection(page, '180')
        _open_similar_wall(page)
        page.wait_for_function("() => handle.probe.wallCardPoint('sim:2') != null", timeout=20000)
        # 同片連按兩次開關只請求一次（先關再開）
        n0 = len(ctl['similar_received'])
        _click_tray_id(page, 'similar')
        page.wait_for_function('() => handle.state().wall.open === null', timeout=5000)
        _open_similar_wall(page)
        assert len(ctl['similar_received']) == n0

        target = items[2]['path']
        _click_wall_card(page, 'sim:2')
        page.wait_for_function(
            '(p) => handle.state().switch.phase === "idle" && String(handle.state().path) === p',
            arg=target, timeout=30000,
        )
        assert page.evaluate('() => handle.state().wall.open') is None
        assert page.evaluate('() => handle.state().path') == target
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 1002', timeout=10000)
        n1 = len(ctl['similar_received'])
        _open_similar_wall(page)
        assert len(ctl['similar_received']) == n1 + 1
        assert f"/api/similar-covers/1002" in ctl['similar_received'][-1] or '1002' in ctl['similar_received'][-1]

        # 壞片卡
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          v.pause();
        }""")
        _click_wall_card(page, 'sim:4')
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=30000)
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        assert page.evaluate('() => handle.state().notice') == '這部播不了'
        page.wait_for_function('() => handle.state().notice === null', timeout=8000)

        # missing
        _click_wall_card(page, 'sim:5')
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=30000)
        assert page.evaluate('() => handle.state().wall.open') == 'similar'

        # 好片（b.mp4 = sim:3）
        _click_wall_card(page, 'sim:3')
        page.wait_for_function("() => String(handle.state().path).endsWith('b.mp4')", timeout=30000)
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=10000)
        assert page.evaluate('() => handle.state().wall.open') is None

        # restoring：點壞片進入 restoring，牆仍開；真射線點別張好片（非目前 path）→ checking → commit
        _ensure_tray_visible(page)
        ok = page.evaluate('p => handle.switchTo({path: p})', str(long_video))
        assert ok is True
        page.wait_for_function(
            '(p) => handle.state().switch.phase === "idle" && String(handle.state().path) === p',
            arg=str(long_video), timeout=30000,
        )
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        _open_similar_wall(page)
        page.wait_for_function("() => handle.probe.wallCardPoint('sim:4') != null", timeout=20000)
        _click_wall_card(page, 'sim:4')  # bad.mp4
        page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=30000)
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        # sim:0 path＝long_video＝目前片會被 pick 忽略；改點 sim:2（a.mp4）
        good = items[2]['path']
        page.evaluate("""() => {
          window.__swPhases = [];
          const inner = handle.switchTo.bind(handle);
          handle.switchTo = (args) => {
            const ok = inner(args);
            const push = () => window.__swPhases.push(handle.state().switch.phase);
            push();
            let n = 0;
            const id = setInterval(() => {
              push();
              if (++n > 180 || handle.state().switch.phase === 'idle') clearInterval(id);
            }, 16);
            return ok;
          };
        }""")
        _click_wall_card(page, 'sim:2')
        page.wait_for_function(
            '(p) => handle.state().switch.phase === "idle" && String(handle.state().path) === p',
            arg=good, timeout=40000,
        )
        phases = page.evaluate('() => window.__swPhases || []')
        assert 'checking' in phases, phases
        assert page.evaluate('() => handle.state().wall.open') is None

        # W3c：commit 到 B（兩段，第二段 bad）→ 換段 error → 暫停＋提示、牆可再開、不踢出
        page.evaluate('() => { window.exits = []; }')
        b = path('b.mp4')
        bad = path('bad.mp4')
        _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
        _install_b_two_parts_bad_second(page, b, bad)
        _ensure_tray_visible(page)
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id != null', timeout=10000)
        _open_similar_wall(page)
        page.wait_for_function("() => handle.probe.wallCardPoint('sim:3') != null", timeout=20000)
        _click_wall_card(page, 'sim:3')
        page.wait_for_function(
            "() => handle.state().switch.phase === 'idle' && String(handle.state().path).endsWith('b.mp4')",
            timeout=30000,
        )
        page.wait_for_function('() => handle.state().partCount === 2', timeout=10000)
        page.wait_for_function("() => handle.probe.trayPoint('part:1') != null", timeout=5000)
        _ensure_tray_visible(page)
        _click_tray_id(page, 'part:1')
        page.wait_for_function(
            "() => handle.state().partIndex === 1 && handle.state().time.paused === true"
            " && handle.state().notice === '這部播不了'",
            timeout=15000,
        )
        assert page.evaluate('() => exits.length') == 0
        _ensure_tray_visible(page)
        _open_similar_wall(page)
        _wait_similar_maps(page)
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        assert page.evaluate('() => exits.length') == 0
    finally:
        _assert_similar_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


# ── TASK-224b-T11：劇照牆 ─────────────────────────────────────────────
# e2e 斷言多於產品碼：卡上允許；理由見 TASK-224b-T11。


def _stills_urls(n=18, *, portrait_at=5):
    """劇照 URL：多數 800×534，指定一張直式 562×800。"""
    return [f'/t11-still/{i}.png' for i in range(n)], portrait_at


def _install_stills_routes(page, video_path, *, stills=None, n_stills=18, similar_delay=False,
                           similar_body=None, parts_extra=None, video_id=7,
                           b_stills=None, parts_delay=False):
    """parts／劇照 PNG／similar-covers 一律 fulfill；禁 continue_/fallback。"""
    urls, portrait_at = _stills_urls(n_stills)
    if stills is not None:
        urls = list(stills)
        portrait_at = 0
    landscape = _png_bytes(800, 534)
    portrait = _png_bytes(562, 800)
    items = similar_body if similar_body is not None else _similar_fake_items(video_path)
    token = quote(str(video_path), safe='')
    b_token = quote(path('b.mp4'), safe='')
    if b_stills is None:
        b_stills = ['/t11-still/still-b.png']
    ctl = {
        'stills': urls, 'portrait_at': portrait_at,
        'b_stills': list(b_stills), 'b_token': b_token,
        'similar_received': [], 'similar_handled': 0,
        'still_received': [], 'still_handled': 0,
        'parts_received': [], 'parts_handled': 0,
        'similar_delay': similar_delay, 'pending': [],
        'parts_delay': parts_delay, 'parts_pending': [],
        'items': items, 'parts_extra': parts_extra or {},
        'video_id': video_id, 'token': token,
    }

    def _parts_payload(url):
        payload = {
            'success': True,
            'parts': [{'url': f'/api/gallery/video?path={token}', 'token': ''}],
            'index': 0,
            'video_id': ctl['video_id'],
            'user_rating': 0,
            'stills': list(ctl['stills']),
            'number': 'A-001',
        }
        if ctl['b_token'] in url:
            payload.update({
                'parts': [{'url': f"/api/gallery/video?path={ctl['b_token']}", 'token': ''}],
                'video_id': 4242, 'number': 'B-001',
                'stills': list(ctl['b_stills']),
            })
        for k, v in ctl['parts_extra'].items():
            payload[k] = v
        return payload

    def on_similar(route):
        ctl['similar_received'].append(route.request.url)
        if ctl['similar_delay']:
            ctl['pending'].append(route)
            return
        route.fulfill(json={'results': ctl['items']})
        ctl['similar_handled'] += 1

    def on_still(route):
        ctl['still_received'].append(route.request.url)
        url = route.request.url
        idx = None
        for i, u in enumerate(ctl['stills']):
            if u in url:
                idx = i
                break
        blob = portrait if idx == ctl['portrait_at'] else landscape
        if 'still-b' in url:
            blob = landscape
        route.fulfill(status=200, content_type='image/png', body=blob)
        ctl['still_handled'] += 1

    def on_parts(route):
        ctl['parts_received'].append(route.request.url)
        url = route.request.url
        if ctl['parts_delay'] and ctl['b_token'] in url:
            ctl['parts_pending'].append(route)
            return
        route.fulfill(json=_parts_payload(url))
        ctl['parts_handled'] += 1

    page.route(lambda url: '/api/gallery/video/parts' in url, on_parts)
    page.route(lambda url: '/t11-still/' in url or 'still-b' in url, on_still)
    page.route(lambda url: 'similar-covers' in url, on_similar)

    def rebind_parts():
        """後註冊優先：蓋過 _install_switch_routes 的 parts continue_/fulfill。"""
        page.route(lambda url: '/api/gallery/video/parts' in url, on_parts)

    ctl['rebind_parts'] = rebind_parts
    return ctl


def _assert_stills_accounted(ctl):
    assert len(ctl['similar_received']) == ctl['similar_handled'], (
        f"similar recv={len(ctl['similar_received'])} handled={ctl['similar_handled']}"
    )
    assert len(ctl['still_received']) == ctl['still_handled'], (
        f"still recv={len(ctl['still_received'])} handled={ctl['still_handled']}"
    )
    assert len(ctl['parts_received']) == ctl['parts_handled'], (
        f"parts recv={len(ctl['parts_received'])} handled={ctl['parts_handled']}"
    )


def _start_vr_stills(page, video_path, *, notice_ms=4000, switch_timeout_ms=20000):
    page.evaluate(
        """([p, nms, sms]) => {
          window.exits = []; window.fallbacks = []; window.picks = [];
          window.handle = vrModule.playInVr({
            path: p,
            onExit: x => exits.push(x),
            onPick: p => picks.push(p),
          }, {
            webPlay: path => fallbacks.push(path),
            loadThree: window.__loadThree,
            noticeMs: nms,
            switchTimeoutMs: sms,
          });
        }""",
        [str(video_path), notice_ms, switch_timeout_ms],
    )
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)
    page.wait_for_function('() => handle.state().work && handle.state().work.video_id != null', timeout=10000)


def _open_stills_wall(page):
    _ensure_tray_visible(page)
    assert page.evaluate("() => handle.probe.trayPoint('stills')") is not None, 'stills button missing'
    _click_tray_id(page, 'stills')
    try:
        page.wait_for_function("() => handle.state().wall.open === 'stills'", timeout=15000)
    except Exception:
        snap = page.evaluate("""() => ({
          wall: handle.state().wall, tray: handle.probe.trayPoint('stills'),
          work: handle.state().work,
        })""")
        raise AssertionError(f'stills wall did not open: {snap}') from None


def _wait_still_maps(page, n=18):
    page.wait_for_function("""(n) => {
      if (handle.state().wall.open !== 'stills') return false;
      if ((handle.state().wall.cards || []).length !== n) return false;
      for (let i = 0; i < n; i++) {
        const c = handle.probe.wallCard('still', i);
        if (!c || !c.map || !c.map.image || !(c.map.image.w > 0)) return false;
      }
      return true;
    }""", arg=n, timeout=60000)


def _stills_underline_sample(page):
    return page.evaluate("""() => {
      const c = window.__trayCanvas;
      const b = handle.probe.trayBtn('stills');
      if (!c || !b) return null;
      const sx = c.width / b.sw, sy = c.height / b.sh;
      const x0 = Math.floor(b.x * sx), y0 = Math.floor(b.y * sy);
      const x1 = Math.ceil((b.x + b.w) * sx), y1 = Math.ceil((b.y + b.h) * sy);
      const { data, width } = c.getContext('2d').getImageData(0, 0, c.width, c.height);
      let n = 0, sum = 0;
      const yLo = Math.floor(y0 + (y1 - y0) * 0.65);
      for (let y = yLo; y < y1; y++) {
        for (let x = x0; x < x1; x++) {
          const i = (y * width + x) * 4;
          if (data[i + 3] > 180 && data[i] > 200 && data[i + 1] > 200 && data[i + 2] > 200) {
            n++; sum += x + y * 3;
          }
        }
      }
      return { n, sum };
    }""")


def _still_azimuth_report(page, i):
    """繞 wallPose 的水平方位角（度）與卡寬角（度）。"""
    return page.evaluate("""(i) => {
      const pose = handle.probe.wallPose();
      const card = handle.probe.wallCard('still', i);
      if (!pose || !card) return null;
      const ox = pose.position.x, oy = pose.position.y, oz = pose.position.z;
      const p = card.center;
      const dx = p.x - ox, dy = p.y - oy, dz = p.z - oz;
      const horiz = Math.hypot(dx, dz);
      const az = Math.atan2(-dx, -dz) * 180 / Math.PI;
      const halfW = (card.size.w / 2);
      const widthDeg = 2 * Math.atan(halfW / horiz) * 180 / Math.PI;
      return { az, widthDeg, horiz, size: card.size, url: card.url };
    }""", i)


def test_vr_stills_open_span_and_close(page, long_video):
    """e2e 1：入口／D8 跨度／25→18／4 張對稱／關牆／A 收；貼圖規格。"""
    import math
    _install_tray_canvas_hook(page)
    ctl = _install_stills_routes(page, long_video, n_stills=25)
    try:
        _start_vr_stills(page, long_video)
        _set_projection(page, '180')
        page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
        before_u = _stills_underline_sample(page)
        t0 = page.evaluate('() => handle.state().time.current')
        _open_stills_wall(page)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        assert page.evaluate('() => handle.state().wall.cards.length') == 18
        after_u = _stills_underline_sample(page)
        assert after_u and before_u and (after_u['n'] != before_u['n'] or after_u['sum'] != before_u['sum']), (
            before_u, after_u,
        )
        _wait_still_maps(page, 18)

        # 順序＝回應前 18
        for i in range(18):
            info = page.evaluate('([id, i]) => handle.probe.wallCard(id, i)', ['still', i])
            assert info and info['url'] == ctl['stills'][i], (i, info)

        # D8：最下排 12／17
        r12 = _still_azimuth_report(page, 12)
        r17 = _still_azimuth_report(page, 17)
        r0 = _still_azimuth_report(page, 0)
        assert r12 and r17 and r0, (r12, r17, r0)
        center_span = abs(r12['az'] - r17['az'])
        # 兩端卡寬取平均（理論同排同寬）
        width_deg = (r12['widthDeg'] + r17['widthDeg']) / 2
        span = center_span + width_deg
        print('T11-D8', {
            'center_span': center_span, 'width_deg': width_deg, 'span': span,
            'r12': r12, 'r17': r17, 'r0_size_w': r0['size']['w'], 'r12_size_w': r12['size']['w'],
        })
        assert abs(span - 160) <= 1.0, (span, center_span, width_deg)
        assert abs(width_deg - 26) <= 1.0, width_deg
        assert r0['size']['w'] < r12['size']['w'], (r0['size'], r12['size'])

        # 同排相鄰不重疊（下排 12–13）
        r13 = _still_azimuth_report(page, 13)
        adj = abs(r12['az'] - r13['az'])
        avg_w = (r12['widthDeg'] + r13['widthDeg']) / 2
        assert adj > avg_w, (adj, avg_w)

        # 貼圖規格＋記憶體
        maps = []
        mem = 0.0
        for i in range(18):
            info = page.evaluate('([id, i]) => handle.probe.wallCard(id, i)', ['still', i])
            m = info['map']
            assert 'srgb' in str(m['colorSpace']).lower(), m['colorSpace']
            assert m['generateMipmaps'] is True, m
            maps.append({
                'i': i, 'w': m['image']['w'], 'h': m['image']['h'],
                'colorSpace': m['colorSpace'], 'generateMipmaps': m['generateMipmaps'],
                'minFilter': m['minFilter'],
            })
            mem += m['image']['w'] * m['image']['h'] * 4 * (4 / 3)
        mem_mb = mem / (1024 * 1024)
        print('T11-MAPS', maps)
        print('T11-MEM_MB', mem_mb)

        page.wait_for_timeout(10000)
        assert page.evaluate('() => handle.state().tray.visible') is True
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        t1 = page.evaluate('() => handle.state().time.current')
        assert t1 > t0, (t0, t1)

        _click_tray_id(page, 'stills')
        page.wait_for_function('() => handle.state().wall.open === null', timeout=5000)
        assert page.evaluate('() => handle.state().time.paused') is False

        _open_stills_wall(page)
        _press_button(page, 'right', 'a-button', 1)
        _press_button(page, 'right', 'a-button', 0)
        page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
        assert page.evaluate('() => handle.state().wall.open') is None

        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # 4 張：單排左右對稱
        ctl4 = _install_stills_routes(page, long_video, n_stills=4)
        try:
            _start_vr_stills(page, long_video)
            _set_projection(page, '180')
            _open_stills_wall(page)
            assert page.evaluate('() => handle.state().wall.cards.length') == 4
            a0 = _still_azimuth_report(page, 0)
            a3 = _still_azimuth_report(page, 3)
            assert abs(a0['az'] + a3['az']) <= 1.0, (a0, a3)
        finally:
            _assert_stills_accounted(ctl4)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
    finally:
        _assert_stills_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


TRIGGER_ONLY = """(() => {
  const pad = { gamepad: { mapping: '', buttons: [{ id: 'trigger', type: 'analog', eventTrigger: 'select' }], axes: [] }, numHapticActuators: 0 };
  const controllerConfig = { profileId: 'generic-trigger', fallbackProfileIds: [], layout: { left: pad, right: pad } };
  window.xrDevice = new IWER.XRDevice({ ...IWER.metaQuest3, controllerConfig }); window.xrDevice.installRuntime({ forceInstall: true });
})();"""


def _js(page, expr):
    return page.evaluate(f'() => {expr}')


def _pulse(page, hand, gesture):
    for value in (1, 0):
        page.evaluate("([h, g, v]) => xrDevice.hands[h].updateGestureButton(g, v)", [hand, gesture, value])
        _wait_frames(page, 3)


def _use_hands(page, hands):
    page.evaluate("m => { xrDevice.primaryInputMode = m; }", 'hand' if hands else 'controller')
    page.wait_for_function("k => handle.state().input.kind === k", arg='thumb' if hands else 'pad', timeout=5000)
    _wait_frames(page, 5)


def _aim_screen(page):
    _right_controller_index(page)
    _aim_right_dir(page, 0.0, 0.342, -0.940)
    _wait_frames(page, 3)


def test_vr_hand_thumb_gestures(page, long_video):
    _enter_vr_projection(page, long_video)
    page.evaluate("() => { window.__hud = new Set(); const f = () => { __hud.add(handle.state().hud.mode); requestAnimationFrame(f); }; f(); }")
    _use_hands(page, True)
    _pulse(page, 'left', 'tap')
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    page.evaluate("() => xrDevice.hands.right.updatePinchValue(1)"); _wait_frames(page, 3)
    page.evaluate("() => xrDevice.hands.right.updatePinchValue(0)"); _wait_frames(page, 3)
    page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
    assert _js(page, 'handle.state().tray.visible') is False
    page.evaluate("() => { document.querySelector('[data-vr-player]').currentTime = 50; }")
    page.wait_for_function('() => Math.abs(handle.state().time.current - 50) < 1', timeout=5000)
    for _ in range(3):
        _pulse(page, 'left', 'swipe-left')
    page.wait_for_function('() => handle.state().time.current < 25', timeout=5000)
    assert abs(_js(page, 'handle.state().time.current') - 20) < 3
    _pulse(page, 'left', 'swipe-forward')
    page.wait_for_function("() => handle.state().hud.mode === 'zoom' && handle.state().hud.text === '110%'", timeout=3000)
    assert abs(_js(page, 'handle.state().view.Z') - 1.1) < 1e-6
    _pulse(page, 'left', 'swipe-backward')
    page.wait_for_function('() => handle.state().view.Z === 1', timeout=3000)
    t0 = _js(page, 'handle.state().time.current')
    page.evaluate("() => xrDevice.hands.left.updateGestureButton('swipe-left', 1)")
    page.wait_for_timeout(2000)
    page.evaluate("() => xrDevice.hands.left.updateGestureButton('swipe-left', 0)")
    page.wait_for_timeout(800)
    assert abs(_js(page, 'handle.state().time.current') - t0 + 10) < 3
    assert 'exit' not in _js(page, '[...__hud]') and _js(page, 'exits.length') == 0
    page.evaluate('handle.exit()')


def test_vr_source_switch_and_controller_pause(page, long_video):
    _enter_vr_projection(page, long_video)
    _set_paused(page, True)
    _ensure_tray_visible(page)
    right = _right_controller_index(page)
    page.wait_for_function("() => handle.probe.trayPoint('bar', 0.8) != null", timeout=5000)
    _aim_right_at(page, right, page.evaluate("() => handle.probe.trayPoint('bar', 0.8)"))
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=5000)
    snap = '[handle.state().time.current, handle.state().tray.mark, handle.state().time.paused, handle.state().tray.visible]'
    before = _js(page, snap)
    _use_hands(page, True)
    page.wait_for_timeout(500)
    assert _js(page, snap) == before
    _use_hands(page, False)
    _aim_screen(page)
    _trigger(page, 0)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
    _press_button(page, 'right', 'a-button', 1); _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
    _wait_frames(page, 10)
    assert _js(page, 'handle.state().tray.visible') is False
    page.evaluate('handle.exit()')


@pytest.mark.parametrize('proj,key,other', [('180', 'Z', 'W'), ('flat', 'W', 'Z')])
def test_vr_zoom_button_reset(page, long_video, proj, key, other):
    if proj == '180':
        _enter_vr_projection(page, long_video)
    else:
        page.evaluate('p => startVr(p)', str(long_video))
        page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    base = _js(page, f'handle.state().view.{key}')
    _press_button(page, 'right', 'a-button', 1); _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, -1)")
    page.wait_for_function("() => handle.state().hud.mode === 'zoom' && handle.state().hud.text !== '100%'", timeout=5000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    before = _js(page, 'handle.state().view')
    assert before[key] != base
    _ensure_tray_visible(page)
    _click_tray_id(page, 'zoom')
    page.wait_for_function(f'(b) => handle.state().view.{key} === b', arg=base, timeout=5000)
    stored = json.loads(_js(page, "localStorage.getItem('oa-vr-view')"))
    after = _js(page, 'handle.state().view')
    assert stored[key] == base and stored['curve'] == before['curve']
    assert all(after[k] == before[k] for k in (other, 'curve', 'yaw', 'tilt'))
    page.evaluate('handle.exit()')


def test_vr_tap_only_pause_opens_tray(page, long_video):
    page.context.add_init_script(script=TRIGGER_ONLY)
    page.goto(URL, wait_until='domcontentloaded')
    _install_vr_hooks(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    assert _js(page, 'handle.state().input.kind') == 'tap'
    _aim_screen(page)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=10000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === true && handle.state().tray.visible === true', timeout=5000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function('() => handle.state().time.paused === false && handle.state().tray.visible === true', timeout=5000)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=8000)
    page.evaluate('handle.exit()')


@pytest.fixture(scope='module')
def sub_library(long_video):
    library = ROOT / 'library'
    for name in ('s1.mp4', 's2.mp4'):
        shutil.copyfile(long_video, library / name)
    for name, text in (
        ('s1.srt', 'alpha one'),
        ('s2.srt', 'alpha two'),
        ('s2.cht.srt', '甲乙丙'),
    ):
        (library / name).write_text(
            f'1\n00:00:00,000 --> 00:01:50,000\n{text}\n',
            encoding='utf-8',
        )
    return library


def _click_cc_row(page, row_id):
    page.wait_for_function('(id) => handle.probe.ccPoint(id) != null', arg=row_id, timeout=8000)
    right = _right_controller_index(page)
    pt = page.evaluate('(id) => handle.probe.ccPoint(id)', row_id)
    assert pt is not None
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    pt = page.evaluate('(id) => handle.probe.ccPoint(id)', row_id)
    assert pt is not None, f'{row_id} layout shifted'
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


def test_vr_subtitle_pick_via_tray(page, sub_library):
    page.evaluate('p => startVr(p)', path('s2.mp4'))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    _set_paused(page, True)
    page.wait_for_function(
        '() => handle.state().sub && handle.state().sub.count === 2 && handle.state().sub.on === true',
        timeout=10000,
    )
    sub = page.evaluate('() => handle.state().sub')
    assert sub['labels'] == ['.srt', '.cht']
    assert sub['label'] == '.srt'
    page.wait_for_function(
        "() => handle.state().sub.text && handle.state().sub.text.startsWith('alpha')",
        timeout=10000,
    )
    _click_tray_id(page, 'cc')
    page.wait_for_function('() => handle.state().cc && handle.state().cc.open === true', timeout=5000)
    page.wait_for_function('() => handle.state().sub.visible === false', timeout=5000)
    _click_cc_row(page, 'cc:1')
    page.wait_for_function('() => handle.state().cc && handle.state().cc.open === false', timeout=5000)
    page.wait_for_function(
        "() => handle.state().sub.label === '.cht' && handle.state().sub.text.startsWith('甲')",
        timeout=10000,
    )
    stored = json.loads(page.evaluate("() => localStorage.getItem('oa-vr-sub')"))
    assert stored == {'on': True, 'kind': '.cht'}
    page.wait_for_function(
        "() => handle.state().sub.placement === 'tray' && handle.state().sub.visible === true",
        timeout=10000,
    )
    page.evaluate('handle.exit()')


def test_vr_subtitle_memory_placement_wall(page, long_video, sub_library):
    ctl = _install_similar_routes(
        page,
        long_video,
        video_parts={
            'parts': [
                {'url': '/api/gallery/video?path=' + quote(path('s1.mp4'), safe=''), 'token': ''},
            ],
        },
    )
    _start_vr_similar(page, path('s1.mp4'))
    _set_paused(page, True)
    page.wait_for_function(
        "() => handle.state().sub && handle.state().sub.count === 1 && handle.state().sub.on === true && handle.state().sub.text.startsWith('alpha')",
        timeout=10000,
    )
    # 單字幕點一下就關
    _click_tray_id(page, 'cc')
    page.wait_for_function(
        '() => handle.state().sub.on === false && handle.state().sub.visible === false',
        timeout=10000,
    )
    stored = json.loads(page.evaluate("() => localStorage.getItem('oa-vr-sub')"))
    assert stored['on'] is False
    # 重進仍是關
    page.evaluate('handle.exit()')
    _start_vr_similar(page, path('s1.mp4'))
    _set_paused(page, True)
    page.wait_for_function('() => handle.state().sub && handle.state().sub.count === 1', timeout=10000)
    sub = page.evaluate('() => handle.state().sub')
    assert sub['on'] is False
    assert sub['visible'] is False
    page.wait_for_function("() => handle.probe.trayPoint('cc') != null", timeout=8000)
    # 驗完記憶後先重新開字幕
    _click_tray_id(page, 'cc')
    page.wait_for_function(
        "() => handle.state().sub.on === true && handle.state().sub.text.startsWith('alpha') && handle.state().sub.placement === 'tray' && handle.state().sub.visible === true",
        timeout=10000,
    )
    # 收托盤回銀幕下緣
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    page.wait_for_function(
        "() => handle.state().sub.placement === 'screen' && handle.state().sub.visible === true",
        timeout=10000,
    )
    # 換成 VR 後貼齊頭
    _set_projection(page, '180')
    page.wait_for_function(
        "() => handle.state().sub.placement === 'rig' && handle.state().sub.visible === true",
        timeout=10000,
    )
    # 牆開字幕收
    _ensure_tray_visible(page)
    page.wait_for_function(
        "() => handle.state().sub.placement === 'tray' && handle.state().sub.visible === true",
        timeout=10000,
    )
    _open_similar_wall(page, ctl)
    page.wait_for_function('() => handle.state().sub.visible === false', timeout=10000)
    _assert_similar_accounted(ctl)
    page.evaluate('handle.exit()')
