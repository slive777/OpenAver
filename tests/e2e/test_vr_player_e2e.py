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
    assert len(data['canvasTextures']) == 2, data['canvasTextures']
    assert data['canvasTextures'] == ['srgb', 'srgb'], data['canvasTextures']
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


def test_vr_pointer_active_only(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
    pointers = page.evaluate('() => handle.state().pointers')
    assert pointers and len(pointers) == 2
    assert all(not p['drawLine'] for p in pointers)
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    assert center is not None
    _aim_right_at(page, right, center)
    page.wait_for_function(
        """(right) => {
          const ps = handle.state().pointers;
          return ps && ps.filter(p => p.drawLine).length === 1 && ps[right].drawLine === true;
        }""",
        arg=right, timeout=5000,
    )
    print('pointers_right_only=' + page.evaluate('() => JSON.stringify(handle.state().pointers)'))
    page.evaluate("() => document.querySelector('[data-vr-player]').play()")
    qx, qy, qz, qw = _quat_from_to(0.0, 0.0, -1.0, 0.0, 1.0, 0.0)
    page.evaluate(
        """([x, y, z, w]) => { xrDevice.controllers.right.quaternion.set(x, y, z, w); }""",
        [qx, qy, qz, qw],
    )
    page.wait_for_function('handle.state().tray.visible === false', timeout=10000)
    pointers = page.evaluate('() => handle.state().pointers')
    assert all(not p['drawLine'] and not p['drawDot'] for p in pointers)
    page.evaluate('handle.exit()')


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


def test_vr_part_button_clears_mark(page, long_video):
    urls = [f'/api/gallery/video?path={quote(str(long_video), safe="")}',
            f'/api/gallery/video?path={quote(path("a.mp4"), safe="")}']
    page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
        'success': True, 'parts': [{'url': url, 'token': ''} for url in urls], 'index': 0,
    }))
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function("handle.state().phase === 'playing' && handle.state().partCount === 2", timeout=20000)
    page.wait_for_function('handle.state().tray.visible === true', timeout=10000)
    page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      v.pause(); v.currentTime = 0;
    }""")
    page.wait_for_function('handle.state().time.paused === true', timeout=5000)
    page.wait_for_function("() => handle.probe.trayPoint('part:1') != null", timeout=5000)
    right = _right_controller_index(page)
    bar0 = page.evaluate("() => handle.probe.trayPoint('bar', 0.02)")
    assert bar0 is not None
    _aim_right_at(page, right, bar0)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=5000)
    bar100 = page.evaluate("() => handle.probe.trayPoint('bar', 100/120)")
    _aim_right_at(page, right, bar100)
    page.wait_for_function('() => handle.state().tray.scrub && Math.abs(handle.state().tray.scrub.frac - 100/120) < 0.04', timeout=5000)
    _trigger(page, 0)
    page.wait_for_function('() => handle.state().tray.mark !== null', timeout=5000)
    part1 = page.evaluate("() => handle.probe.trayPoint('part:1')")
    assert part1 is not None
    _aim_right_at(page, right, part1)
    page.wait_for_function("() => handle.state().tray.hover === 'part:1'", timeout=5000)
    _trigger(page, 1); _trigger(page, 0)
    page.wait_for_function("""() => {
      const t = handle.state();
      return t.partIndex === 1 && t.tray.mark === null && t.time.paused === false && t.time.current < 3;
    }""", timeout=15000)
    print('part_clear=' + page.evaluate('() => JSON.stringify({partIndex:handle.state().partIndex,mark:handle.state().tray.mark,paused:handle.state().time.paused,current:handle.state().time.current})'))
    page.evaluate('handle.exit()')


def _press_button(page, hand, name, value):
    page.evaluate(
        "([hand, name, value]) => xrDevice.controllers[hand].updateButtonValue(name, value)",
        [hand, name, value],
    )
    _wait_frames(page, 3)


def test_vr_a_toggles_tray(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('handle.state().time.paused === false', timeout=5000)
    before = page.evaluate('() => ({ tray: handle.state().tray.visible, paused: handle.state().time.paused })')
    assert before['tray'] is True and before['paused'] is False
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    mid = page.evaluate('() => ({ tray: handle.state().tray.visible, paused: handle.state().time.paused })')
    print(f'a_toggle_hide={mid}')
    assert mid['tray'] is False and mid['paused'] is False
    _press_button(page, 'left', 'x-button', 1)
    _press_button(page, 'left', 'x-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)
    after = page.evaluate('() => ({ tray: handle.state().tray.visible, paused: handle.state().time.paused })')
    print(f'a_toggle_show={after}')
    assert after['tray'] is True and after['paused'] is False
    page.evaluate('handle.exit()')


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


def test_vr_flat_zoom_memory(page, long_video):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    defaults = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    print(f'zoom_defaults={defaults}')
    assert defaults['W'] == pytest.approx(10 / 3)
    assert defaults['curve'] == 2
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, -1)")
    page.wait_for_function('() => handle.state().view.W > 4', timeout=10000)
    w_up = page.evaluate('() => handle.state().view.W')
    print(f'zoom_up_W={w_up}')
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 1)")
    page.wait_for_function('(prev) => handle.state().view.W < prev - 0.3', arg=w_up, timeout=10000)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    released = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    print(f'zoom_released={released}')
    stored = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'zoom_stored={stored}')
    assert stored is not None
    assert json.loads(stored)['W'] == pytest.approx(released['W'])
    right = _right_controller_index(page)
    curves = []
    for _ in range(3):
        page.wait_for_function("() => handle.probe.trayPoint('curve') != null", timeout=5000)
        pt = page.evaluate("() => handle.probe.trayPoint('curve')")
        _aim_right_at(page, right, pt)
        page.wait_for_function("() => handle.state().tray.hover === 'curve'", timeout=5000)
        _trigger(page, 1)
        _trigger(page, 0)
        page.wait_for_function(
            '(prev) => handle.state().view.curve !== prev',
            arg=curves[-1] if curves else 2,
            timeout=5000,
        )
        curves.append(page.evaluate('() => handle.state().view.curve'))
    print(f'curve_seq={curves}')
    assert curves == [0, 1, 2]
    clear = page.evaluate('() => handle.probe.clearColor()')
    print(f'clearColor={clear}')
    assert clear == {'hex': 0, 'alpha': 1}
    released = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    page.evaluate('handle.exit()')
    page.wait_for_function('() => document.querySelector("[data-vr-player]") === null', timeout=5000)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    again = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    print(f'zoom_reenter={again}')
    assert again['W'] == pytest.approx(released['W'])
    assert again['curve'] == released['curve']
    assert errors == [], errors
    page.evaluate('handle.exit()')


def test_vr_vr_stick_vertical_noop(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    # parts fetch can reset projection after setProjection; hold until it stays.
    page.wait_for_function("""() => {
      if (handle.state().projection !== '180') {
        handle.setProjection('180');
        window.__projHold = null;
        return false;
      }
      if (window.__projHold == null) window.__projHold = performance.now();
      return performance.now() - window.__projHold > 1500;
    }""", timeout=20000)
    assert page.evaluate("() => handle.state().projection") == '180'
    before = page.evaluate('() => ({ W: handle.state().view.W, tilt: handle.state().view.tilt, projection: handle.state().projection })')
    print(f'vr_vert_before={before}')
    assert isinstance(before['W'], (int, float)) and before['W'] == pytest.approx(10 / 3)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, -1)")
    _wait_frames(page, 30)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 5)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 1)")
    _wait_frames(page, 30)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 5)
    after = page.evaluate('() => ({ W: handle.state().view.W, tilt: handle.state().view.tilt, projection: handle.state().projection })')
    print(f'vr_vert_after={after}')
    assert after['projection'] == '180'
    assert after['W'] == pytest.approx(before['W'])
    assert after['tilt'] == pytest.approx(before['tilt'])
    page.evaluate('handle.exit()')

def test_vr_flat_diagonal_no_zoom(page, long_video):
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    before = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    storage0 = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'diag_before={before} storage0={storage0}')
    assert isinstance(before['W'], (int, float)) and before['W'] == pytest.approx(10 / 3)
    assert before['curve'] == 2
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
    _wait_frames(page, 10)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0.6, -0.5)")
    _wait_frames(page, 30)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    after = page.evaluate('() => ({ W: handle.state().view.W, curve: handle.state().view.curve })')
    storage1 = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'diag_after={after} storage1={storage1}')
    assert after['W'] == pytest.approx(before['W'])
    assert after['curve'] == before['curve']
    if storage1 and storage1 != storage0:
        parsed = json.loads(storage1)
        assert parsed.get('W') == pytest.approx(before['W'])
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


def test_vr_zoom_vr_diagonal_no_zoom(page, long_video):
    _enter_vr_projection(page, long_video)
    before = page.evaluate('() => ({ Z: handle.state().view.Z, W: handle.state().view.W })')
    storage0 = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'vr_diag_before={before} storage0={storage0}')
    assert before['Z'] == pytest.approx(1)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, -0.5)")
    _wait_frames(page, 30)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, -0.2)")
    _wait_frames(page, 30)
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
    _wait_frames(page, 10)
    after = page.evaluate('() => ({ Z: handle.state().view.Z, W: handle.state().view.W })')
    storage1 = page.evaluate("() => localStorage.getItem('oa-vr-view')")
    print(f'vr_diag_after={after} storage1={storage1}')
    assert after['Z'] == pytest.approx(before['Z'])
    assert after['W'] == pytest.approx(before['W'])
    if storage1 and storage1 != storage0:
        parsed = json.loads(storage1)
        assert parsed.get('Z', 1) == pytest.approx(before['Z'])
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


def _install_gl_recorder(page):
    """Wrap WebGLRenderer + GL upload/draw before startVr so every frame is logged."""
    page.evaluate("""async () => {
      window.__gl = { frame: 0, n: 0, events: [] };
      window.__glTextures = [];
      const classify = (args) => {
        for (const a of args) {
          if (a instanceof HTMLVideoElement) return 'video';
          if (a instanceof HTMLCanvasElement) return 'canvas';
          if (typeof HTMLImageElement !== 'undefined' && a instanceof HTMLImageElement) return 'image';
          if (typeof ImageBitmap !== 'undefined' && a instanceof ImageBitmap) return 'image';
        }
        return 'other';
      };
      const wrapGl = (proto, names, kind) => {
        for (const name of names) {
          const orig = proto[name];
          if (typeof orig !== 'function') continue;
          proto[name] = function(...args) {
            if (window.__gl.frame > 0) {
              const src = kind === 'upload' ? classify(args) : 'other';
              const ev = { seq: ++window.__gl.n, frame: window.__gl.frame, kind, src };
              if (kind === 'upload' && src === 'video') {
                ev.would = window.handle?.state?.().feed?.would ?? null;
              }
              window.__gl.events.push(ev);
            }
            return orig.apply(this, args);
          };
        }
      };
      if (!window.__glProtoWrapped) {
        window.__glProtoWrapped = true;
        wrapGl(WebGL2RenderingContext.prototype, ['texImage2D', 'texSubImage2D'], 'upload');
        wrapGl(WebGL2RenderingContext.prototype, ['drawElements', 'drawArrays'], 'draw');
      }
      window.__loadThree = async () => {
        const T = await import('/static/vendor/three/three.module.js');
        return {
          ...T,
          WebGLRenderer: class extends T.WebGLRenderer {
            constructor(p) {
              super(p);
              window.__glRendererParams = p;
              const orig = this.setAnimationLoop;
              this.setAnimationLoop = (cb) => orig.call(
                this,
                cb
                  ? (t, f) => { window.__gl.frame++; return cb(t, f); }
                  : null,
              );
            }
          },
          CanvasTexture: class extends T.CanvasTexture {
            constructor(c) {
              super(c);
              window.__glTextures.push(this);
            }
          },
        };
      };
    }""")


def _gl_report(page):
    return page.evaluate("""() => {
      const events = window.__gl.events.slice();
      const byFrame = new Map();
      for (const e of events) {
        if (!byFrame.has(e.frame)) byFrame.set(e.frame, []);
        byFrame.get(e.frame).push(e);
      }
      let violations = 0;
      let frames_with_draw = 0;
      for (const [, list] of byFrame) {
        const firstDraw = list.find((e) => e.kind === 'draw');
        if (!firstDraw) continue;
        frames_with_draw++;
        for (const e of list) {
          if (e.kind === 'upload' && e.src !== 'video' && e.seq > firstDraw.seq) violations++;
        }
      }
      const canvas_uploads = events.filter((e) => e.kind === 'upload' && e.src === 'canvas').length;
      return { violations, canvas_uploads, frames_with_draw, events };
    }""")


def _gl_recorder_selfcheck(page):
    page.evaluate("""() => {
      window.__gl.frame = 1;
      const canvas = document.createElement('canvas');
      const gl = canvas.getContext('webgl2');
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, canvas);
    }""")
    report = _gl_report(page)
    print('gl_recorder_selfcheck=' + json.dumps(report))
    assert report['violations'] >= 1, report
    assert report['frames_with_draw'] >= 1, report
    page.evaluate('() => { window.__gl.frame = 0; window.__gl.n = 0; window.__gl.events = []; }')


def _gl_seek_and_toggle_script(page):
    """Seek 20 times with pointer on tray; toggle tray with A a few times."""
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    assert center is not None
    _aim_right_at(page, right, center)
    page.wait_for_function("() => handle.state().tray && handle.state().tray.visible === true", timeout=5000)
    for _ in range(20):
        page.evaluate("""() => {
          const v = document.querySelector('video[data-vr-player]');
          v.currentTime = Math.min((v.currentTime || 0) + 1.5, (v.duration || 120) - 1);
        }""")
        page.wait_for_timeout(150)
        _aim_right_at(page, right, center)
    for _ in range(3):
        _press_button(page, 'right', 'a-button', 1)
        _press_button(page, 'right', 'a-button', 0)
        page.wait_for_timeout(200)
        center = page.evaluate("() => handle.probe.trayPoint('center')")
        if center is not None:
            _aim_right_at(page, right, center)
        _ensure_tray_visible(page)
        center = page.evaluate("() => handle.probe.trayPoint('center')")
        if center is not None:
            _aim_right_at(page, right, center)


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


def _reset_tray_canvas_hook(page):
    page.evaluate('() => { window.__trayCanvas = null; }')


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


def _refresh_tray_for_playing_capture(page):
    """Reset autohide deadline so a playing capture stays visible long enough."""
    _set_paused(page, True)
    _ensure_tray_visible(page)
    if page.evaluate('() => handle.state().tray.visible') is True:
        _press_button(page, 'right', 'a-button', 1)
        _press_button(page, 'right', 'a-button', 0)
        page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)
    _set_paused(page, False)
    page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)


def _capture_tray_png(page, out_path):
    import base64
    _aim_right_dir(page, 0.0, 1.0, 0.0)
    page.wait_for_function("""() => {
      const t = handle.state().tray;
      return t && t.visible === true && t.hover == null;
    }""", timeout=5000)
    _wait_frames(page, 5)
    data_url = page.evaluate("""() => {
      const c = window.__trayCanvas;
      if (!c) return null;
      return c.toDataURL('image/png');
    }""")
    assert data_url and data_url.startswith('data:image/png;base64,'), (
        f'tray canvas missing or not png: {data_url!r}'
    )
    raw = base64.b64decode(data_url.split(',', 1)[1])
    assert raw[:4] == b'\x89PNG'
    path = Path(out_path)
    path.write_bytes(raw)
    assert path.stat().st_size > 0
    return path


def _start_vr3(page, long_video):
    url = f'/api/gallery/video?path={quote(str(long_video), safe="")}'
    page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
        'success': True,
        'parts': [{'url': url, 'token': ''} for _ in range(3)],
        'index': 0,
    }))
    _reset_tray_canvas_hook(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('handle.state().partCount === 3', timeout=10000)
    _set_projection(page, '180')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)


def _start_flat(page, long_video):
    _reset_tray_canvas_hook(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    _set_projection(page, 'flat')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)


def _install_scene_hook(page):
    """讓 playInVr 的 Scene 掛到 window.__scene，供離屏 WebGL 截圖。"""
    page.evaluate("""() => {
      window.__scene = null;
      window.__T = null;
      window.__loadThree = async () => {
        const T = await import('/static/vendor/three/three.module.js');
        window.__T = T;
        return {...T, Scene: class extends T.Scene {
          constructor() { super(); window.__scene = this; }
        }};
      };
    }""")


def _capture_scene_png(page, out_path, *, yawdeg=0, fov=85, dy=-0.25, clear=0x202830):
    """IWER 場景離屏渲染（牆＋托盤同框）；不做頁內 2D 合成。

    劇照貼圖開了 mipmap、綁在 XR 的 GL context；離屏 renderer 看不到。
    截圖前把有 image 的貼圖 clone 一份給離屏用（只影響這一幀匯出）。
    """
    import base64
    _aim_right_dir(page, 0.0, 1.0, 0.0)
    page.wait_for_function("""() => {
      const t = handle.state().tray;
      return t && t.visible === true && window.__scene && window.__T;
    }""", timeout=10000)
    _wait_frames(page, 5)
    data_url = page.evaluate("""([yawdeg, fov, dy, clear]) => {
      const T = window.__T, h = handle.probe.head(), scene = window.__scene;
      if (!T || !scene || !h) return null;
      const restored = [];
      scene.traverse(o => {
        const mats = o.material ? (Array.isArray(o.material) ? o.material : [o.material]) : [];
        for (const mat of mats) {
          const map = mat && mat.map;
          if (!map || !map.image) continue;
          const img = map.image;
          if (!(img.width || img.videoWidth || img.naturalWidth)) continue;
          const fresh = new T.Texture(img);
          fresh.colorSpace = map.colorSpace;
          fresh.wrapS = map.wrapS; fresh.wrapT = map.wrapT;
          fresh.repeat.copy(map.repeat); fresh.offset.copy(map.offset);
          fresh.generateMipmaps = false;
          fresh.minFilter = T.LinearFilter;
          fresh.magFilter = map.magFilter;
          fresh.needsUpdate = true;
          restored.push([mat, map]);
          mat.map = fresh;
          mat.needsUpdate = true;
        }
      });
      const cv = document.createElement('canvas');
      cv.width = 1600; cv.height = 1000;
      const r = new T.WebGLRenderer({canvas: cv, preserveDrawingBuffer: true, antialias: true});
      r.setSize(1600, 1000, false); r.setClearColor(clear, 1);
      const cam = new T.PerspectiveCamera(fov, 1.6, 0.05, 50);
      cam.position.set(h.position.x, h.position.y, h.position.z);
      const a = yawdeg * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
      const dx = h.dir.x * c - h.dir.z * s, dz = h.dir.x * s + h.dir.z * c;
      cam.lookAt(h.position.x + dx, h.position.y + h.dir.y + dy, h.position.z + dz);
      cam.updateMatrixWorld();
      r.render(scene, cam);
      const url = cv.toDataURL('image/png');
      for (const [mat, map] of restored) { mat.map = map; mat.needsUpdate = true; }
      r.dispose();
      return url;
    }""", [yawdeg, fov, dy, clear])
    assert data_url and data_url.startswith('data:image/png;base64,'), (
        f'scene capture failed: {data_url!r}'
    )
    raw = base64.b64decode(data_url.split(',', 1)[1])
    assert raw[:4] == b'\x89PNG'
    path = Path(out_path)
    path.write_bytes(raw)
    assert path.stat().st_size > 0
    return path

def _exit_vr(page):
    page.evaluate('handle.exit()')
    page.wait_for_function('() => document.querySelector("[data-vr-player]") === null', timeout=5000)


def _grad_cover_png(w, h, i):
    """漸層封面 PNG，方便肉眼分辨牆卡。"""
    import struct as _st
    import zlib as _zb
    def chunk(tag, data):
        return _st.pack('>I', len(data)) + tag + data + _st.pack('>I', _zb.crc32(tag + data) & 0xffffffff)
    rows = b''
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            r = (60 + i * 17) % 256
            g = int(255 * x / max(1, w - 1))
            b = int(255 * y / max(1, h - 1))
            border = x < 6 or y < 6 or x >= w - 6 or y >= h - 6
            row += bytes([255, 255, 255, 255]) if border else bytes([r, g, b, 255])
        rows += bytes(row)
    return (
        b'\x89PNG\r\n\x1a\n'
        + chunk(b'IHDR', _st.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0))
        + chunk(b'IDAT', _zb.compress(rows, 6))
        + chunk(b'IEND', b'')
    )


def test_vr_tray_png_export(page, long_video):
    """環境變數觸發的靜態匯出（非斷言）；平常 skip。"""
    out_dir = os.environ.get('OPENAVER_TRAY_PNG_DIR')
    if not out_dir:
        pytest.skip('OPENAVER_TRAY_PNG_DIR not set')
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    import re

    _install_tray_canvas_hook(page)
    _install_scene_hook(page)
    rating = _install_user_rating_route(page)

    # 1) tray-vr-pad：VR、features 開、星空心
    _install_stills_routes(page, long_video, n_stills=18)
    _start_vr_stills(page, long_video, notice_ms=8000)
    _set_projection(page, '180')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    page.wait_for_function(
        "() => handle.state().work && handle.state().work.video_id != null"
        " && handle.probe.trayPoint('star') != null"
        " && handle.probe.trayPoint('similar') != null"
        " && handle.probe.trayPoint('stills') != null",
        timeout=10000,
    )
    assert page.evaluate('() => handle.state().work.justGold') is False
    _set_paused(page, True)
    _ensure_tray_visible(page)
    _capture_tray_png(page, out / 'tray-vr-pad.png')

    # 3) tray-vr-gold：同場點星變金
    _click_tray_star(page)
    page.wait_for_function('() => handle.state().work.justGold === true', timeout=5000)
    _aim_right_dir(page, 0.0, 1.0, 0.0)
    page.wait_for_function("() => handle.state().tray.hover == null", timeout=5000)
    _wait_frames(page, 5)
    _capture_tray_png(page, out / 'tray-vr-gold.png')
    _exit_vr(page)

    # 2) tray-flat-pad：一般片
    _reset_tray_canvas_hook(page)
    _install_stills_routes(page, long_video, n_stills=6)
    _start_vr_stills(page, long_video, notice_ms=8000)
    _set_projection(page, 'flat')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    page.wait_for_function("() => handle.probe.trayPoint('star') != null", timeout=10000)
    _set_paused(page, True)
    _ensure_tray_visible(page)
    _capture_tray_png(page, out / 'tray-flat-pad.png')
    _exit_vr(page)

    # 4–5) 相似片牆＋托盤同框（IWER 場景）
    def on_cover(route):
        url = route.request.url
        m = re.search(r'/(\d+)\.png', url)
        i = int(m.group(1)) if m else 0
        body = _grad_cover_png(200, 150, i) if '/vr/' in url else _grad_cover_png(160, 240, i)
        route.fulfill(status=200, content_type='image/png', body=body)

    _reset_tray_canvas_hook(page)
    ctl_sim = _install_similar_routes(page, long_video)
    page.route(lambda url: 't10-cover' in url, on_cover)
    _start_vr_similar(page, long_video, notice_ms=8000)
    _set_projection(page, '180')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    _open_similar_wall(page, ctl_sim)
    _wait_similar_maps(page)
    _wait_frames(page, 30)
    page.wait_for_timeout(1500)
    _set_paused(page, True)
    _ensure_tray_visible(page)
    _capture_scene_png(page, out / 'tray-wall-open.png', yawdeg=0, fov=85, dy=-0.25)
    _capture_scene_png(page, out / 'similar-vr-wall.png', yawdeg=0, fov=85, dy=-0.15)
    _exit_vr(page)

    _reset_tray_canvas_hook(page)
    items_flat = _similar_fake_items(long_video)
    for it in items_flat:
        it['is_vr'] = False
    ctl_sim_f = _install_similar_routes(page, long_video, body=items_flat)
    page.route(lambda url: 't10-cover' in url, on_cover)
    _start_vr_similar(page, long_video, notice_ms=8000)
    _set_projection(page, 'flat')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    _open_similar_wall(page, ctl_sim_f)
    _wait_similar_maps(page)
    _wait_frames(page, 30)
    page.wait_for_timeout(1500)
    _set_paused(page, True)
    _ensure_tray_visible(page)
    _capture_scene_png(page, out / 'similar-flat-wall.png', yawdeg=0, fov=85, dy=-0.15)
    _exit_vr(page)

    # 6) 劇照牆
    _reset_tray_canvas_hook(page)
    _install_stills_routes(page, long_video, n_stills=18)

    def on_still(route):
        m = re.search(r'/(\d+)\.png', route.request.url)
        i = int(m.group(1)) if m else 0
        body = _grad_cover_png(562, 800, i) if i == 5 else _grad_cover_png(800, 534, i)
        route.fulfill(status=200, content_type='image/png', body=body)

    page.route(lambda url: '/t11-still/' in url, on_still)
    _start_vr_stills(page, long_video, notice_ms=8000)
    _set_projection(page, '180')
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    _open_stills_wall(page)
    _wait_still_maps(page, 18)
    _wait_frames(page, 30)
    page.wait_for_timeout(3000)
    page.wait_for_function("() => handle.state().wall.open === 'stills'", timeout=5000)
    _ensure_tray_visible(page)
    # 略抬頭看得到三排劇照，托盤仍留在畫面下方
    _capture_scene_png(page, out / 'stills-wall.png', yawdeg=0, fov=115, dy=0.15)
    _exit_vr(page)

    # 7) 播不了：托盤右下角「這部播不了」
    _reset_tray_canvas_hook(page)
    _install_pick_parts(page, long_video, video_id=7, user_rating=0, number='A-001')
    page.evaluate(
        """([p, nms]) => {
          window.exits = []; window.fallbacks = [];
          window.handle = vrModule.playInVr({
            path: p,
            onExit: x => exits.push(x),
          }, {
            webPlay: path => fallbacks.push(path),
            loadThree: window.__loadThree,
            noticeMs: nms,
            switchTimeoutMs: 8000,
          });
        }""",
        [str(long_video), 12000],
    )
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
    _set_projection(page, '180')
    page.evaluate('p => handle.switchTo({path: p})', path('bad.mp4'))
    page.wait_for_function("() => handle.state().notice === '這部播不了'", timeout=20000)
    _ensure_tray_visible(page)
    _capture_tray_png(page, out / 'hud-unplayable.png')
    _exit_vr(page)

    for name in (
        'tray-vr-pad.png',
        'tray-flat-pad.png',
        'tray-vr-gold.png',
        'tray-wall-open.png',
        'similar-vr-wall.png',
        'similar-flat-wall.png',
        'stills-wall.png',
        'hud-unplayable.png',
    ):
        p = out / name
        assert p.is_file() and p.stat().st_size > 0
        assert p.read_bytes()[:4] == b'\x89PNG'

    _assert_rating_accounted(rating)


def _start_gl_session(page, long_video, mode):
    if mode == 'vr3':
        url = f'/api/gallery/video?path={quote(str(long_video), safe="")}'
        page.route('**/api/gallery/video/parts?*', lambda route: route.fulfill(json={
            'success': True,
            'parts': [{'url': url, 'token': ''} for _ in range(3)],
            'index': 0,
        }))
        page.evaluate('p => startVr(p)', str(long_video))
        page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
        page.wait_for_function('handle.state().partCount === 3', timeout=10000)
        _set_projection(page, '180')
    else:
        page.evaluate('p => startVr(p)', str(long_video))
        page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
        _set_projection(page, 'flat')


@pytest.mark.parametrize('mode', ['vr3', 'flat'])
def test_vr_gl_upload_order(page, long_video, mode):
    """INV-U1: non-video uploads must finish before the frame's first draw."""
    _install_gl_recorder(page)
    _gl_recorder_selfcheck(page)
    _start_gl_session(page, long_video, mode)
    _gl_seek_and_toggle_script(page)
    report = _gl_report(page)
    print(
        'gl_upload_order='
        + json.dumps({
            'mode': mode,
            'violations': report['violations'],
            'canvas_uploads': report['canvas_uploads'],
            'frames_with_draw': report['frames_with_draw'],
        })
    )
    assert report['violations'] == 0, report
    assert report['canvas_uploads'] >= 10, report
    assert report['frames_with_draw'] > 0, report
    page.evaluate('handle.exit()')
    page.wait_for_function('() => document.querySelector("[data-vr-player]") === null', timeout=5000)



def test_vr_ui_texture_spec(page, long_video):
    """INV-T2: tray/HUD canvas texture size, filters, colorSpace."""
    _install_gl_recorder(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    data = page.evaluate("""async () => {
      const T = await import('/static/vendor/three/three.module.js');
      const list = window.__glTextures || [];
      return {
        count: list.length,
        tray: list[0] ? {
          w: list[0].image.width, h: list[0].image.height,
          generateMipmaps: list[0].generateMipmaps,
          minFilter: list[0].minFilter,
          colorSpace: list[0].colorSpace,
        } : null,
        hud: list[1] ? {
          w: list[1].image.width, h: list[1].image.height,
          generateMipmaps: list[1].generateMipmaps,
          minFilter: list[1].minFilter,
          colorSpace: list[1].colorSpace,
        } : null,
        linearFilter: T.LinearFilter,
      };
    }""")
    print('ui_texture_spec=' + json.dumps(data))
    assert data['count'] == 2
    assert data['tray']['w'] == 1523 and data['tray']['h'] == 448
    assert data['hud']['w'] == 739 and data['hud']['h'] == 148
    assert data['tray']['generateMipmaps'] is False
    assert data['hud']['generateMipmaps'] is False
    assert data['tray']['minFilter'] == data['linearFilter']
    assert data['hud']['minFilter'] == data['linearFilter']
    assert data['tray']['colorSpace'] == 'srgb'
    assert data['hud']['colorSpace'] == 'srgb'
    assert 1.35 <= data['tray']['w'] / 1088 <= 1.45
    assert ('di' + 'ag') not in page.evaluate("() => Object.keys(handle.state())")
    assert page.evaluate('() => window.__glRendererParams?.antialias') is False
    page.evaluate('handle.exit()')


def test_vr_loading_notice_not_over_tray(page, long_video):
    """INV-H1: tray open → notice cell, not HUD loading; tray closed → HUD loading."""
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.evaluate("""() => {
      document.querySelector('video[data-vr-player]').dispatchEvent(new Event('waiting'));
    }""")
    samples = []
    for _ in range(16):
        page.wait_for_timeout(50)
        samples.append(page.evaluate("""() => ({
          mode: handle.state().hud.mode, notice: handle.state().notice,
        })"""))
    print('loading_notice_open=' + json.dumps(samples[-1]))
    assert all(s['mode'] != 'loading' for s in samples), samples
    assert samples[-1]['notice'] == '載入中…'
    page.evaluate("""() => {
      document.querySelector('video[data-vr-player]').dispatchEvent(new Event('playing'));
    }""")
    page.wait_for_function('() => handle.state().notice === null', timeout=5000)
    _press_button(page, 'right', 'a-button', 1)
    _press_button(page, 'right', 'a-button', 0)
    page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
    page.evaluate("""() => {
      document.querySelector('video[data-vr-player]').dispatchEvent(new Event('waiting'));
    }""")
    page.wait_for_function("() => handle.state().hud.mode === 'loading'", timeout=5000)
    closed = page.evaluate('() => ({ mode: handle.state().hud.mode, notice: handle.state().notice })')
    print('loading_notice_closed=' + json.dumps(closed))
    assert closed['mode'] == 'loading'
    assert closed['notice'] is None
    page.evaluate("""() => {
      document.querySelector('video[data-vr-player]').dispatchEvent(new Event('playing'));
    }""")
    page.evaluate('handle.exit()')


def test_vr_ui_upload_rate(page, long_video):
    """INV-U4: paused tray → 0 canvas uploads / 5s; playing → ≤6 / 5s."""
    _install_gl_recorder(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    assert center is not None
    _aim_right_at(page, right, center)
    page.evaluate("() => document.querySelector('video[data-vr-player]').pause()")
    page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
    page.wait_for_timeout(1000)
    _aim_right_at(page, right, center)
    page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        visible = page.evaluate('() => handle.state().tray && handle.state().tray.visible')
        assert visible is True, f'paused-window tray collapsed: visible={visible}'
        _aim_right_at(page, right, center)
        page.wait_for_timeout(200)
    paused = _gl_report(page)
    print('upload_rate_paused=' + json.dumps({
        'canvas_uploads': paused['canvas_uploads'],
    }))
    assert paused['canvas_uploads'] == 0, paused
    page.evaluate("() => document.querySelector('video[data-vr-player]').play()")
    page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
    page.wait_for_timeout(1000)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    _aim_right_at(page, right, center)
    page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        visible = page.evaluate('() => handle.state().tray && handle.state().tray.visible')
        assert visible is True, f'playing-window tray collapsed: visible={visible}'
        center = page.evaluate("() => handle.probe.trayPoint('center')")
        if center is not None:
            _aim_right_at(page, right, center)
        page.wait_for_timeout(200)
    playing = _gl_report(page)
    print('upload_rate_playing=' + json.dumps({
        'canvas_uploads': playing['canvas_uploads'],
    }))
    assert playing['canvas_uploads'] >= 2, playing
    assert playing['canvas_uploads'] <= 6, playing
    page.evaluate('handle.exit()')



def _video_upload_stats(page):
    return page.evaluate("""() => {
      const events = window.__gl.events.filter(e => e.kind === 'upload' && e.src === 'video');
      const byFrame = new Map();
      for (const e of events) {
        byFrame.set(e.frame, (byFrame.get(e.frame) || 0) + 1);
      }
      let maxPerFrame = 0;
      for (const n of byFrame.values()) maxPerFrame = Math.max(maxPerFrame, n);
      return {
        total: events.length,
        maxPerFrame,
        wouldTrue: events.filter(e => e.would === true).length,
        wouldFalse: events.filter(e => e.would === false).length,
      };
    }""")


def _stick_seek_burst(page, right, count, hold_ms=120):
    """Push thumbstick ~120ms after armed, release; wait feed.gen each time."""
    last_target = None
    for i in range(count):
        center = page.evaluate("() => handle.probe.trayPoint('center')")
        if center is not None:
            _aim_right_at(page, right, center)
        # 留足快轉空間（接近片尾時 +10 會夾在 duration 上）
        cur = page.evaluate('() => handle.state().time.current')
        dur = page.evaluate('() => handle.state().time.duration') or 120
        if cur > dur - 40:
            page.evaluate(
                f'() => {{ const v = document.querySelector("video[data-vr-player]");'
                f' v.currentTime = 5; }}'
            )
            page.wait_for_function(
                '() => handle.state().time.current < 10',
                timeout=5000,
            )
            page.wait_for_timeout(300)
        gen0 = page.evaluate('() => handle.state().feed.gen')
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
        page.wait_for_function(
            '() => {'
            '  const t = handle.state().tray;'
            '  const h = handle.state().hud;'
            '  return (t && t.seekTarget != null) || (h && h.mode === "seek");'
            '}',
            timeout=8000,
        )
        page.wait_for_timeout(hold_ms)
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
        page.wait_for_function(
            f'() => handle.state().feed && handle.state().feed.gen > {gen0}',
            timeout=10000,
        )
        last_target = page.evaluate(
            "() => document.querySelector('video[data-vr-player]').currentTime"
        )
        page.wait_for_function(
            '() => { const f = handle.state().feed; return f && f.would === false; }',
            timeout=10000,
        )
    return last_target


def test_vr_feed_seek_gate(page, long_video):
    """INV-U2 e2e: stick seeks freeze video uploads."""
    _install_gl_recorder(page)
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().feed != null', timeout=5000)
    # 從片頭附近開始，避免連推把 currentTime 推到片尾
    page.evaluate("""() => {
      const v = document.querySelector('video[data-vr-player]');
      v.pause();
      v.currentTime = 5;
    }""")
    page.wait_for_function(
        'handle.state().time.paused === true && handle.state().time.current < 10',
        timeout=5000,
    )
    page.evaluate("() => document.querySelector('video[data-vr-player]').play()")
    page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    assert center is not None
    _aim_right_at(page, right, center)
    page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
    gen0 = page.evaluate('() => handle.state().feed.gen')
    print('seek_gate_start=' + json.dumps({
        'gen0': gen0,
        'time': page.evaluate('() => handle.state().time'),
    }))

    last_target = _stick_seek_burst(page, right, 20, hold_ms=120)
    _set_paused(page, True)
    _ensure_tray_visible(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    if center is not None:
        _aim_right_at(page, right, center)
    last_target = _stick_seek_burst(page, right, 10, hold_ms=120) or last_target

    stats = _video_upload_stats(page)
    gen1 = page.evaluate('() => handle.state().feed.gen')
    final = page.evaluate("""() => ({
      current: handle.state().time.current,
      feed: handle.state().feed,
    })""")
    print('feed_seek_gate=' + json.dumps({
        'stats': stats, 'gen0': gen0, 'gen1': gen1, 'final': final, 'last_target': last_target,
    }))
    assert stats['wouldTrue'] == 0, stats
    assert stats['maxPerFrame'] <= 1, stats
    assert stats['total'] >= 10, stats
    assert gen1 - gen0 >= 20, (gen0, gen1)
    assert last_target is not None
    assert abs(final['current'] - last_target) < 2.5, final
    assert final['feed']['would'] is False
    assert final['feed']['pending'] is False
    page.evaluate('handle.exit()')
    page.wait_for_function('() => document.querySelector("[data-vr-player]") === null', timeout=5000)



def test_vr_feed_auto_next_gate(page, long_video):
    """Source freeze on auto-next: no would=true video uploads; new part uploads; settles."""
    _install_gl_recorder(page)
    # 與 GL 記錄器搭配用 _start_gl_session(vr3)；_start_vr3 還等 __trayCanvas
    _start_gl_session(page, long_video, 'vr3')
    page.wait_for_function('() => handle.state().feed != null', timeout=5000)
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    if center is not None:
        _aim_right_at(page, right, center)
    page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
    page.evaluate("""() => {
      const v = document.querySelector('video[data-vr-player]');
      v.currentTime = Math.max(0, (v.duration || 120) - 0.3);
    }""")
    page.wait_for_function('() => handle.state().partIndex === 1', timeout=20000)
    uploads_at_switch = page.evaluate('() => handle.state().feed.uploads')
    page.wait_for_function('() => handle.state().phase === "playing"', timeout=15000)
    page.wait_for_function(
        f'() => handle.state().feed && handle.state().feed.uploads >= {uploads_at_switch + 1}',
        timeout=15000,
    )
    if center is not None:
        center = page.evaluate("() => handle.probe.trayPoint('center')")
        if center is not None:
            _aim_right_at(page, right, center)
    stats = _video_upload_stats(page)
    final = page.evaluate('() => handle.state().feed')
    print('feed_auto_next=' + json.dumps({
        'stats': stats, 'feed': final, 'uploads_at_switch': uploads_at_switch,
        'partIndex': page.evaluate('() => handle.state().partIndex'),
    }))
    assert page.evaluate('() => handle.state().partIndex') == 1
    assert stats['wouldTrue'] == 0, stats
    assert final['uploads'] - uploads_at_switch >= 1, (uploads_at_switch, final)
    assert final['would'] is False
    assert final['pending'] is False
    page.evaluate('handle.exit()')


def test_vr_seek_commit_timing(page, long_video):
    """INV-F2 wiring: push holds gen; release commits once within HELD_SETTLE+150ms."""
    page.evaluate('p => startVr(p)', str(long_video))
    page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
    page.wait_for_function('() => handle.state().feed != null', timeout=5000)
    right = _right_controller_index(page)
    center = page.evaluate("() => handle.probe.trayPoint('center')")
    assert center is not None
    _aim_right_at(page, right, center)
    gen0 = page.evaluate('() => handle.state().feed.gen')
    page.evaluate(f'() => {{ window.__seekTiming = {{ gen0: {gen0}, releaseAt: null, genAt: null, gen1: null }}; }}')
    page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
    page.wait_for_function(
        '() => {'
        '  const t = handle.state().tray;'
        '  const h = handle.state().hud;'
        '  return (t && t.seekTarget != null) || (h && h.mode === "seek");'
        '}',
        timeout=8000,
    )
    page.wait_for_timeout(400)
    mid_gen = page.evaluate('() => handle.state().feed.gen')
    assert mid_gen == gen0, f'gen moved while pushing: {mid_gen} vs {gen0}'
    page.evaluate("""() => {
      window.__seekTiming.releaseAt = performance.now();
      xrDevice.controllers.left.updateAxes('thumbstick', 0, 0);
    }""")
    page.wait_for_function(
        f'() => handle.state().feed && handle.state().feed.gen > {gen0}',
        timeout=5000,
    )
    timing = page.evaluate("""() => {
      window.__seekTiming.genAt = performance.now();
      window.__seekTiming.gen1 = handle.state().feed.gen;
      return window.__seekTiming;
    }""")
    delay = timing['genAt'] - timing['releaseAt']
    print('seek_commit_timing=' + json.dumps({'timing': timing, 'delay': delay}))
    assert timing['gen1'] == gen0 + 1, timing
    assert delay <= 80 + 150, delay
    page.wait_for_timeout(200)
    assert page.evaluate('() => handle.state().feed.gen') == gen0 + 1
    page.evaluate('handle.exit()')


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


def test_vr_switch_pending_ops(page, long_video):
    """loading 期間搖桿／扳機操作擋門；置中／拖視角／A 放行；之後仍可 commit。"""
    import math
    b = path('b.mp4')
    ctl = _install_switch_routes(page, b, delay_preflight=False, delay_body=True)
    try:
        _start_vr_switch(page, long_video)
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function("() => handle.state().switch.phase === 'loading'", timeout=10000)
        snap = page.evaluate("""() => {
          const s = handle.state();
          return {
            time: s.time.current, W: s.view.W, Z: s.view.Z, yaw: s.view.yaw, tilt: s.view.tilt,
            projection: s.projection, swap: s.swap, paused: s.time.paused, tray: s.tray.visible,
          };
        }""")
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
        _wait_frames(page, 20)
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 1)")
        _wait_frames(page, 20)
        page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
        mid = page.evaluate("""() => {
          const s = handle.state();
          return { time: s.time.current, W: s.view.W, Z: s.view.Z };
        }""")
        assert abs(mid['time'] - snap['time']) < 2.5, (snap['time'], mid['time'])
        assert mid['W'] == snap['W']
        assert mid['Z'] == snap['Z']

        _aim_right_dir(page, 0.0, math.sin(math.radians(20)), -math.cos(math.radians(20)))
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 1)")
        _wait_frames(page, 3)
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 0)")
        _wait_frames(page, 5)
        page.evaluate("() => handle.setProjection(handle.state().vr ? 'flat' : '180')")
        page.evaluate("() => handle.setSwap(!handle.state().swap)")
        blocked = page.evaluate("""() => {
          const s = handle.state();
          return { projection: s.projection, swap: s.swap, paused: s.time.paused };
        }""")
        assert blocked['projection'] == snap['projection']
        assert blocked['swap'] == snap['swap']
        assert blocked['paused'] == snap['paused']

        center_pt = page.evaluate("() => handle.probe.trayPoint('center')")
        assert center_pt is not None, 'loading 期間 tray center 必須可取'
        right_index = _right_controller_index(page)
        _aim_right_at(page, right_index, center_pt)
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 1)")
        _wait_frames(page, 3)
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 0)")
        _wait_frames(page, 5)
        after_center = page.evaluate("""() => {
          const s = handle.state();
          return { projection: s.projection, swap: s.swap, paused: s.time.paused, tray: s.tray.visible };
        }""")
        assert after_center['projection'] == snap['projection']
        assert after_center['swap'] == snap['swap']
        assert after_center['paused'] == snap['paused']
        assert after_center['tray'] == snap['tray']

        # 拖視角放行
        yaw0 = page.evaluate('() => handle.state().view.yaw')
        _aim_right_dir(page, 0.0, math.sin(math.radians(25)), -math.cos(math.radians(25)))
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 1)")
        _wait_frames(page, 2)
        _aim_right_dir(page, 0.5, math.sin(math.radians(25)), -math.cos(math.radians(25)))
        _wait_frames(page, 12)
        page.evaluate("() => xrDevice.controllers.right.updateButtonValue('trigger', 0)")
        yaw1 = page.evaluate('() => handle.state().view.yaw')
        assert yaw1 != yaw0, (yaw0, yaw1)

        _press_button(page, 'right', 'a-button', 1)
        _press_button(page, 'right', 'a-button', 0)
        page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)

        _release_gate(ctl, 'body')
        page.wait_for_function(
            "() => handle.state().switch.phase === 'idle' && String(handle.state().path).endsWith('b.mp4')",
            timeout=20000,
        )
        assert page.evaluate("() => handle.state().switch.phase") == 'idle'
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


def _set_mark_beyond_five(page):
    """造『剛才位置』記號，並讓 time.current > 5（W3b 起點）。"""
    page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      v.pause(); v.currentTime = 10;
    }""")
    page.wait_for_function(
        '() => handle.state().time.paused === true && Math.abs(handle.state().time.current - 10) < 1',
        timeout=5000,
    )
    right = _right_controller_index(page)
    bar10 = page.evaluate("() => handle.probe.trayPoint('bar', 10/120)")
    assert bar10 is not None
    _aim_right_at(page, right, bar10)
    page.wait_for_function("() => handle.state().tray.hover === 'bar'", timeout=5000)
    _trigger(page, 1)
    page.wait_for_function('() => handle.state().tray.scrub !== null', timeout=5000)
    bar50 = page.evaluate("() => handle.probe.trayPoint('bar', 50/120)")
    _aim_right_at(page, right, bar50)
    page.wait_for_function(
        '() => handle.state().tray.scrub && Math.abs(handle.state().tray.scrub.frac - 50/120) < 0.04',
        timeout=5000,
    )
    _trigger(page, 0)
    page.wait_for_function(
        '() => handle.state().tray.mark !== null && handle.state().time.current > 5',
        timeout=5000,
    )
    return page.evaluate("""() => ({
      mark: handle.state().tray.mark, time: handle.state().time.current, path: handle.state().path,
    })""")


def _assert_w3b_restored(page, before, notice_ms=1500):
    after = page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      const s = handle.state();
      return {
        phase: s.switch.phase, path: s.path, time: s.time.current, paused: s.time.paused,
        muted: v && v.muted, frozen: s.feed && s.feed.frozen, exits: exits.length,
        mark: s.tray && s.tray.mark, notice: s.notice,
      };
    }""")
    assert after['phase'] == 'idle', after
    assert after['path'] == before['path'], after
    assert abs(after['time'] - before['time']) <= 2.0, (before['time'], after['time'])
    assert after['muted'] is False, after
    assert after['frozen'] is False, after
    assert after['mark'] == before['mark'], (before['mark'], after['mark'])
    assert after['paused'] is True, after
    assert after['exits'] == 0, after
    assert after['notice'] == '這部播不了', after
    page.wait_for_function('() => handle.state().notice === null', timeout=max(6000, notice_ms + 3000))


@pytest.mark.parametrize('kind', ['missing', 'bad', 'body_timeout', 'preflight_timeout'])
def test_vr_switch_w3b(page, long_video, kind):
    """INV-W3b：四種換片失敗皆回 A、暫停、notice、不踢出。"""
    notice_ms = 1500
    ctl = None
    try:
        timeout_ms = 1500 if kind in ('body_timeout', 'preflight_timeout') else 20000
        _start_vr_switch(page, long_video, switch_timeout_ms=timeout_ms, notice_ms=notice_ms)
        before = _set_mark_beyond_five(page)
        assert before['mark'] is not None
        assert before['time'] > 5

        if kind == 'missing':
            _press_button(page, 'right', 'a-button', 1)
            _press_button(page, 'right', 'a-button', 0)
            page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
            page.evaluate('() => handle.switchTo({path: "/no/such/video.mp4"})')
            page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=10000)
            page.wait_for_function("() => handle.state().hud.mode === 'notice'", timeout=5000)
            hud = page.evaluate('() => ({ mode: handle.state().hud.mode, text: handle.state().hud.text })')
            assert hud['mode'] == 'notice'
            assert hud['text'] == '這部播不了'
            # 到期前開托盤，驗 state().notice；再等到期
            _press_button(page, 'right', 'a-button', 1)
            _press_button(page, 'right', 'a-button', 0)
            page.wait_for_function('() => handle.state().tray.visible === true', timeout=5000)
            page.wait_for_function("() => handle.state().notice === '這部播不了'", timeout=3000)
            assert page.evaluate('() => handle.state().wall.open') is None
            _assert_w3b_restored(page, before, notice_ms=notice_ms)
            return

        if kind == 'bad':
            target = path('bad.mp4')
            page.evaluate('p => handle.switchTo({path: p})', target)
            page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=15000)
            mid = page.evaluate('() => handle.state().notice')
            assert mid == '這部播不了', mid
            page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=20000)
            assert page.evaluate('() => handle.state().wall.open') is None
            _assert_w3b_restored(page, before, notice_ms=notice_ms)
            return

        b = path('b.mp4')
        if kind == 'body_timeout':
            ctl = _install_switch_routes(page, b, delay_preflight=False, delay_body=True)
            page.evaluate('p => handle.switchTo({path: p})', str(b))
            page.wait_for_function("() => handle.state().switch.phase === 'loading'", timeout=10000)
            page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=10000)
            mid = page.evaluate('() => handle.state().notice')
            assert mid == '這部播不了', mid
            page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=20000)
            assert page.evaluate('() => handle.state().wall.open') is None
            _assert_w3b_restored(page, before, notice_ms=notice_ms)
            return

        # preflight_timeout：checking 期間原片仍播（設記號後先恢復播放）
        ctl = _install_switch_routes(page, b, delay_preflight=True, delay_body=True)
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          v.play().catch(() => {});
        }""")
        page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
        before = page.evaluate("""() => ({
          mark: handle.state().tray.mark, time: handle.state().time.current, path: handle.state().path,
        })""")
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function("() => handle.state().switch.phase === 'checking'", timeout=5000)
        page.wait_for_function("() => handle.state().notice === '載入中…'", timeout=5000)
        t0 = page.evaluate('() => handle.state().time.current')
        _wait_frames(page, 30)
        t1 = page.evaluate('() => handle.state().time.current')
        assert t1 > t0, (t0, t1)
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=10000)
        assert page.evaluate('() => handle.state().wall.open') is None
        # 點擊前時間以 switch 當下為準（播放中會前進）
        _assert_w3b_restored(page, before, notice_ms=notice_ms)
    finally:
        if ctl is not None:
            _release_gate(ctl, 'preflight')
            _release_gate(ctl, 'body')
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_switch_chain_fail(page, long_video):
    """loading 中改點失敗路徑；restoring 途中再點仍回 A，且舊失敗字先變載入中。"""
    notice_ms = 1500
    b = path('b.mp4')
    ctl = _install_switch_routes(page, b, delay_preflight=False, delay_body=True)
    try:
        _start_vr_switch(page, long_video, switch_timeout_ms=20000, notice_ms=notice_ms)
        before = _set_mark_beyond_five(page)
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function("() => handle.state().switch.phase === 'loading'", timeout=10000)
        page.evaluate('() => handle.switchTo({path: "/no/such/video.mp4"})')
        page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=15000)
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=20000)
        _assert_w3b_restored(page, before, notice_ms=notice_ms)
    finally:
        _release_gate(ctl, 'preflight')
        _release_gate(ctl, 'body')
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')

    # 第二段：bad 回退途中點 C → 舊失敗字先變載入中（預檢暫扣 ≥300ms）→ 再 restoring → 回 A
    held_c = []
    try:
        _start_vr_switch(page, long_video, switch_timeout_ms=20000, notice_ms=notice_ms)
        before2 = _set_mark_beyond_five(page)
        page.evaluate('p => handle.switchTo({path: p})', path('bad.mp4'))
        page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=15000)

        def is_c_video(url):
            return (
                '/api/gallery/video?' in url
                and '/parts' not in url
                and ('no/such/chain' in url or 'no%2Fsuch%2Fchain' in url)
            )

        def on_c_hold(route):
            if route.request.headers.get('range') == 'bytes=0-0':
                held_c.append(route)
                return
            route.abort()

        page.route(is_c_video, on_c_hold)
        page.evaluate('() => handle.switchTo({path: "/no/such/chain.mp4"})')
        page.wait_for_function(
            "() => handle.state().switch.phase !== 'idle' && handle.state().notice === '載入中…'",
            timeout=5000,
        )
        for route in list(held_c):
            try:
                route.fulfill(status=404, body='missing')
            except Exception:
                pass
        held_c.clear()
        page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=10000)
        page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=20000)
        _assert_w3b_restored(page, before2, notice_ms=notice_ms)
    finally:
        for route in list(held_c):
            try:
                route.abort()
            except Exception:
                pass
        held_c.clear()
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_switch_restore_fails(page, long_video):
    """restoring 期間 A 的請求被 abort：仍回 idle、不踢出、可再 switchTo。"""
    notice_ms = 1500
    a_token = quote(str(long_video), safe='')
    seen = []

    def on_a_restore(route):
        req = route.request
        seen.append({
            'method': req.method,
            'range': req.headers.get('range'),
            'url_has_path': a_token in req.url,
            'resource': req.resource_type,
        })
        route.abort()

    _start_vr_switch(page, long_video, notice_ms=notice_ms)
    before = _set_mark_beyond_five(page)
    page.evaluate('p => handle.switchTo({path: p})', path('bad.mp4'))
    page.wait_for_function("() => handle.state().switch.phase === 'restoring'", timeout=15000)
    page.route(
        lambda url: (
            '/api/gallery/video?' in url
            and '/parts' not in url
            and '/keyframes' not in url
            and a_token in url
        ),
        on_a_restore,
    )
    page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=20000)
    print('restore_a_reqs=' + json.dumps(seen[:5]))
    after = page.evaluate("""() => {
      const v = document.querySelector('[data-vr-player]');
      const s = handle.state();
      return {
        phase: s.switch.phase, exits: exits.length,
        muted: v && v.muted, frozen: s.feed && s.feed.frozen,
      };
    }""")
    assert after['phase'] == 'idle', after
    assert after['exits'] == 0, after
    assert after['muted'] is False, after
    assert after['frozen'] is False, after
    # 仍可 switchTo 別張（離開 idle）
    page.evaluate('() => handle.switchTo({path: "/no/such/after-restore.mp4"})')
    page.wait_for_function("() => handle.state().switch.phase !== 'idle'", timeout=5000)
    page.wait_for_function("() => handle.state().switch.phase === 'idle'", timeout=10000)
    assert before['path'] == page.evaluate('() => handle.state().path')
    page.evaluate('handle.exit()')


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


def test_vr_switch_w3c(page, long_video):
    """commit B 後換段觸發元素 error：暫停＋notice、不踢出。"""
    notice_ms = 1500
    b = path('b.mp4')
    bad = path('bad.mp4')
    ctl = _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
    _install_b_two_parts_bad_second(page, b, bad)
    try:
        _start_vr_switch(page, long_video, notice_ms=notice_ms)
        page.evaluate('p => handle.switchTo({path: p})', str(b))
        page.wait_for_function(
            "() => handle.state().switch.phase === 'idle' && String(handle.state().path).endsWith('b.mp4')",
            timeout=20000,
        )
        page.wait_for_function('() => handle.state().partCount === 2', timeout=10000)
        page.wait_for_function("() => handle.probe.trayPoint('part:1') != null", timeout=5000)
        right = _right_controller_index(page)
        part1 = page.evaluate("() => handle.probe.trayPoint('part:1')")
        _aim_right_at(page, right, part1)
        page.wait_for_function("() => handle.state().tray.hover === 'part:1'", timeout=5000)
        _trigger(page, 1)
        _trigger(page, 0)
        page.wait_for_function(
            "() => handle.state().partIndex === 1 && handle.state().time.paused === true"
            " && handle.state().notice === '這部播不了'",
            timeout=15000,
        )
        snap = page.evaluate("""() => ({
          path: handle.state().path, paused: handle.state().time.paused,
          notice: handle.state().notice, exits: exits.length, fallbacks: fallbacks.length,
          el: !!document.querySelector('[data-vr-player]'),
        })""")
        assert str(snap['path']).endswith('b.mp4'), snap
        assert snap['paused'] is True
        assert snap['notice'] == '這部播不了'
        assert snap['exits'] == 0
        assert snap['fallbacks'] == 0
        assert snap['el'] is True
        page.wait_for_function('() => handle.state().notice === null', timeout=6000)
    finally:
        _release_gate(ctl, 'preflight')
        _release_gate(ctl, 'body')
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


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


def test_vr_pick_hidden_when_picked(page, long_video):
    rating = _install_user_rating_route(page)
    try:
        _start_vr_pick(page, long_video, parts={'video_id': 7, 'user_rating': 2})
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        assert page.evaluate("() => handle.probe.trayPoint('star')") is None
        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        _start_vr_pick(page, long_video, parts={'video_id': None, 'user_rating': 0, 'number': 'NULL-ID'})
        page.wait_for_function('() => handle.state().tray && handle.state().tray.title && handle.state().tray.title.includes("NULL-ID")', timeout=10000)
        assert page.evaluate('() => handle.state().work.video_id') is None
        assert page.evaluate("() => handle.probe.trayPoint('star')") is None
    finally:
        _release_rating_gate(rating)
        _assert_rating_accounted(rating)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


@pytest.mark.parametrize('fail_kind', ['success_false', 'http_500'])
def test_vr_pick_failure_rollback(page, long_video, fail_kind):
    if fail_kind == 'success_false':
        rating = _install_user_rating_route(page, response={'success': False, 'results': [{'ok': True}]})
    else:
        rating = _install_user_rating_route(page, status=500, response={'success': False})
    _install_tray_canvas_hook(page)
    try:
        _start_vr_pick(page, long_video, notice_ms=1500, parts={'video_id': 7, 'user_rating': 0})
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        _ensure_tray_visible(page)
        _click_tray_star(page)
        page.wait_for_function("() => handle.state().notice === '精選儲存失敗'", timeout=5000)
        work = page.evaluate('() => handle.state().work')
        assert work['user_rating'] == 0
        assert work['justGold'] is False
        assert page.evaluate('() => picks') == []
        assert page.evaluate('() => exits') == []
        assert _count_gold_pixels(page) == 0
        page.wait_for_function('() => handle.state().notice === null', timeout=6000)
    finally:
        _release_rating_gate(rating)
        _assert_rating_accounted(rating)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_pick_inflight_switch(page, long_video):
    a = str(long_video)
    b = path('b.mp4')
    rating = _install_user_rating_route(page, delay=True)
    rating2 = None
    try:
        _start_vr_pick(page, a, parts={'video_id': 7, 'user_rating': 0})
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        _click_tray_star(page)
        page.wait_for_function('() => handle.state().work.justGold === true', timeout=3000)
        assert len(rating['pending']) == 1

        _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
        ok = page.evaluate('p => handle.switchTo({path: p})', b)
        assert ok is True, page.evaluate('() => handle.state().switch')
        page.wait_for_function('() => String(handle.state().path).endsWith("b.mp4")', timeout=20000)
        page.wait_for_function('() => handle.state().switch.phase === "idle"', timeout=10000)
        b_work_before = page.evaluate('() => JSON.parse(JSON.stringify(handle.state().work))')

        rating['response'] = {'success': True, 'results': [{'ok': True}]}
        _release_rating_gate(rating)
        page.wait_for_function('() => window.picks.length === 1', timeout=5000)
        assert page.evaluate('() => picks') == [{'path': a, 'value': 3}]
        b_work_after = page.evaluate('() => JSON.parse(JSON.stringify(handle.state().work))')
        assert b_work_after['justGold'] is False
        assert b_work_after == b_work_before
        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        rating2 = _install_user_rating_route(page, delay=True, response={'success': False})
        _start_vr_pick(page, a, parts={'video_id': 7, 'user_rating': 0})
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        page.evaluate('() => { window.picks = []; }')
        _click_tray_star(page)
        page.wait_for_function('() => handle.state().work.justGold === true', timeout=3000)
        _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
        ok2 = page.evaluate('p => handle.switchTo({path: p})', b)
        assert ok2 is True, page.evaluate('() => handle.state().switch')
        page.wait_for_function('() => String(handle.state().path).endsWith("b.mp4")', timeout=20000)
        snap = page.evaluate('() => JSON.parse(JSON.stringify(handle.state().work))')
        _release_rating_gate(rating2)
        page.wait_for_timeout(300)
        after = page.evaluate('() => JSON.parse(JSON.stringify(handle.state().work))')
        assert after == snap
        assert page.evaluate('() => picks') == []
    finally:
        _release_rating_gate(rating)
        _assert_rating_accounted(rating)
        if rating2 is not None:
            _release_rating_gate(rating2)
            _assert_rating_accounted(rating2)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_pick_inflight_exit(page, long_video):
    a = str(long_video)
    page_errors = []
    console_errors = []

    def on_pageerror(err):
        page_errors.append(str(err))

    def on_console(msg):
        if msg.type == 'error':
            console_errors.append(msg.text)

    page.on('pageerror', on_pageerror)
    page.on('console', on_console)
    try:
        rating = _install_user_rating_route(page, delay=True)
        try:
            _start_vr_pick(page, a, parts={'video_id': 7, 'user_rating': 0})
            page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
            _click_tray_star(page)
            page.wait_for_function('() => handle.state().work.justGold === true', timeout=3000)
            assert len(rating['pending']) == 1
            page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)
            _release_rating_gate(rating)
            page.wait_for_function('() => window.picks.length === 1', timeout=5000)
            assert page.evaluate('() => picks') == [{'path': a, 'value': 3}]
            assert page_errors == [], page_errors
            assert console_errors == [], console_errors
        finally:
            _release_rating_gate(rating)
            _assert_rating_accounted(rating)

        page_errors.clear()
        console_errors.clear()
        rating_fail = _install_user_rating_route(page, delay=True, response={'success': False})
        try:
            page.evaluate('() => { window.picks = []; }')
            _start_vr_pick(page, a, parts={'video_id': 7, 'user_rating': 0})
            page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
            _click_tray_star(page)
            page.wait_for_function('() => handle.state().work.justGold === true', timeout=3000)
            page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)
            _release_rating_gate(rating_fail)
            page.wait_for_timeout(400)
            assert page.evaluate('() => picks') == []
            assert page_errors == [], page_errors
            assert console_errors == [], console_errors
        finally:
            _release_rating_gate(rating_fail)
            _assert_rating_accounted(rating_fail)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
    finally:
        page.remove_listener('pageerror', on_pageerror)
        page.remove_listener('console', on_console)


def test_vr_pick_gold_survives_switch_back(page, long_video):
    """A 點金 → 換 B → 換回 A：justGold 仍 true，可再點取消。"""
    a = str(long_video)
    b = path('b.mp4')
    rating = _install_user_rating_route(page)
    _install_tray_canvas_hook(page)
    a_token = quote(a, safe='')
    a_parts = {
        'success': True,
        'parts': [{'url': f'/api/gallery/video?path={a_token}', 'token': ''}],
        'index': 0,
        'video_id': 7,
        'user_rating': 0,
        'stills': [],
        'number': 'A-001',
    }

    def on_a_parts(route):
        if a_token in route.request.url:
            route.fulfill(json=a_parts)
        else:
            route.fallback()

    page.route('**/api/gallery/video/parts?*', on_a_parts)
    try:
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
            [a, 4000],
        )
        page.wait_for_function('handle.state().tray && handle.state().tray.visible === true', timeout=20000)
        page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)

        _click_tray_star(page)
        page.wait_for_function('() => window.picks.length === 1', timeout=5000)
        assert page.evaluate('() => picks[0]') == {'path': a, 'value': 3}
        assert page.evaluate('() => handle.state().work.justGold') is True

        _install_switch_routes(page, b, delay_preflight=False, delay_body=False)
        # switch routes 的 parts 對非 B 走 continue_；重掛 A mock 讓 LIFO 優先（fallback→B）
        page.route('**/api/gallery/video/parts?*', on_a_parts)
        ok = page.evaluate('p => handle.switchTo({path: p})', b)
        assert ok is True
        page.wait_for_function('() => String(handle.state().path).endsWith("b.mp4")', timeout=20000)
        page.wait_for_function('() => handle.state().switch.phase === "idle"', timeout=10000)
        assert page.evaluate('() => handle.state().work.justGold') is False

        # 模擬真後端：A 再載入時 parts 已是金
        a_parts['user_rating'] = 3
        ok2 = page.evaluate('p => handle.switchTo({path: p})', a)
        assert ok2 is True
        page.wait_for_function(
            '(p) => String(handle.state().path).endsWith("long.mp4") || String(handle.state().path) === p',
            arg=a,
            timeout=20000,
        )
        page.wait_for_function('() => handle.state().switch.phase === "idle"', timeout=10000)
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        assert page.evaluate('() => handle.state().work.justGold') is True
        assert page.evaluate("() => handle.probe.trayPoint('star')") is not None
        _ensure_tray_visible(page)
        _wait_frames(page, 5)
        assert _count_gold_pixels(page) > 0

        _click_tray_star(page)
        page.wait_for_function('() => window.picks.length === 2', timeout=5000)
        assert rating['received'][-1]['body'] == {'file_path': a, 'tier': 'none'}
        assert page.evaluate('() => picks.at(-1)') == {'path': a, 'value': 0}
        _wait_frames(page, 5)
        assert _count_gold_pixels(page) == 0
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


def _expected_label_lines(item):
    acts = [a for a in item.get('actresses') or [] if isinstance(a, str) and a.strip()]
    lines = []
    if len(acts) == 1:
        lines.append(acts[0])
    elif len(acts) > 1:
        lines.append(acts[0] + f'+{len(acts) - 1}')
    if item.get('number'):
        lines.append(item['number'])
    return lines


def _expected_star_tier(rating):
    return {1: 'bronze', 2: 'silver', 3: 'gold'}.get(int(rating or 0))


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


def _release_similar_gate(ctl):
    ctl['delay'] = False
    for route in list(ctl['pending']):
        try:
            if ctl['status'] >= 400:
                route.fulfill(status=ctl['status'], body='err')
            else:
                route.fulfill(json={'results': ctl['items']})
            ctl['similar_handled'] += 1
        except Exception:
            pass
    ctl['pending'].clear()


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


def _underline_sample(page):
    """「相似片」鈕區塊底線（亮色細條）像素簽名。"""
    return page.evaluate("""() => {
      const c = window.__trayCanvas;
      const b = handle.probe.trayBtn('similar');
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


def test_vr_similar_open_close_hold(page, long_video):
    """e2e 1：開牆／再按關／A 收；托盤 10 秒不收；底線；播放前進。"""
    _install_tray_canvas_hook(page)
    ctl = _install_similar_routes(page, long_video)
    try:
        _start_vr_similar(page, long_video)
        _set_projection(page, '180')
        page.wait_for_function('() => window.__trayCanvas != null', timeout=10000)
        before_u = _underline_sample(page)
        t0 = page.evaluate('() => handle.state().time.current')
        _open_similar_wall(page, ctl)
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        after_u = _underline_sample(page)
        assert after_u and before_u and (after_u['n'] != before_u['n'] or after_u['sum'] != before_u['sum']), (before_u, after_u)
        page.wait_for_timeout(10000)
        assert page.evaluate('() => handle.state().tray.visible') is True
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        t1 = page.evaluate('() => handle.state().time.current')
        assert t1 > t0, (t0, t1)
        _click_tray_id(page, 'similar')
        page.wait_for_function('() => handle.state().wall.open === null', timeout=5000)
        assert page.evaluate('() => handle.state().time.paused') is False
        _open_similar_wall(page, ctl)
        _press_button(page, 'right', 'a-button', 1)
        _press_button(page, 'right', 'a-button', 0)
        page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
        assert page.evaluate('() => handle.state().wall.open') is None
    finally:
        _assert_similar_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_similar_cards_labels_stars(page, long_video):
    """e2e 2–3：VR／flat 比例與未裁切、labelLines／starTier、星色 token。"""
    ctl = _install_similar_routes(page, long_video)
    items = ctl['items']
    try:
        _start_vr_similar(page, long_video)
        _set_projection(page, '180')
        _open_similar_wall(page)
        _wait_similar_maps(page)
        for i in range(12):
            info = page.evaluate('(id) => handle.probe.wallCard(id)', f'sim:{i}')
            assert info, i
            assert info['size']['w'] > info['size']['h'], (i, info['size'])
            assert info['map']['repeat'] == [1, 1], info['map']
            assert info['map']['offset'] == [0, 0], info['map']
            assert 'srgb' in str(info['map']['colorSpace']).lower(), info['map']['colorSpace']
            iw, ih = info['map']['image']['w'], info['map']['image']['h']
            disp = info['size']['w'] / info['size']['h']
            src = iw / ih
            assert abs(disp / src - 1) <= 0.02, (i, disp, src)
            assert info['labelLines'] == _expected_label_lines(items[i]), (i, info['labelLines'], items[i])
            assert info['starTier'] == _expected_star_tier(items[i]['user_rating']), (i, info['starTier'])

        # 設 oklch 後讀 1×1 像素（fillStyle 字串可能仍是 oklch）
        colors = page.evaluate("""() => {
          const c = document.createElement('canvas');
          c.width = c.height = 1;
          const ctx = c.getContext('2d', { colorSpace: 'srgb' });
          const read = (s) => {
            ctx.fillStyle = s;
            ctx.fillRect(0, 0, 1, 1);
            const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
            return [r, g, b];
          };
          return {
            bronze: read('oklch(0.72 0.13 52)'),
            silver: read('oklch(0.87 0.07 235)'),
            gold: read('oklch(0.88 0.14 78)'),
          };
        }""")
        hexes = {'bronze': '#e48b53', 'silver': '#a8dcfc', 'gold': '#ffcb63'}

        def parse_hex(hx):
            h = hx[1:]
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))

        for k, hx in hexes.items():
            a = tuple(colors[k])
            b = parse_hex(hx)
            assert all(abs(a[i] - b[i]) <= 3 for i in range(3)), (k, a, b)

        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # flat 牆：直式
        _start_vr_similar(page, long_video)
        _set_projection(page, 'flat')
        _open_similar_wall(page)
        _wait_similar_maps(page)
        for i in range(12):
            info = page.evaluate('(id) => handle.probe.wallCard(id)', f'sim:{i}')
            assert info['size']['w'] < info['size']['h'], (i, info['size'])
    finally:
        _assert_similar_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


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


def test_vr_similar_gl_and_anchor(page, long_video):
    """e2e 6–7：牆開著 INV-U1／U3／U4；INV-A1 低頭開牆；置中重擺。"""
    import math
    ctl = _install_similar_routes(page, long_video)
    _install_gl_recorder(page)
    try:
        _start_vr_similar(page, long_video)
        _set_projection(page, '180')
        _open_similar_wall(page)
        page.wait_for_function("() => handle.probe.wallPose() != null", timeout=10000)
        base = page.evaluate('() => handle.probe.wallPose()')
        _click_tray_id(page, 'similar')  # close
        page.wait_for_function('() => handle.state().wall.open === null', timeout=5000)
        # 頭往下 25° 後再開：牆應仍用 trayAnchor（與基準差 <1 cm）
        page.evaluate("""() => {
          const deg = 25 * Math.PI / 180;
          const s = Math.sin(deg / 2), c = Math.cos(deg / 2);
          xrDevice.quaternion.set(s, 0, 0, c);
        }""")
        _wait_frames(page, 5)
        _open_similar_wall(page)
        tilted = page.evaluate('() => handle.probe.wallPose()')
        d = math.dist(
            [base['position']['x'], base['position']['y'], base['position']['z']],
            [tilted['position']['x'], tilted['position']['y'], tilted['position']['z']],
        )
        assert d < 0.01, (d, base, tilted)

        # INV-A1：同一頭錨下牆角（含底板）與托盤角仰角區間不相交，牆整段高於托盤
        elev = page.evaluate("""() => {
          const head = handle.probe.head()?.position;
          const wall = handle.probe.wallCorners();
          const tray = handle.probe.trayCorners();
          if (!head || !wall || !tray) return null;
          const elevs = (pts) => pts.map((p) => {
            const dx = p.x - head.x, dy = p.y - head.y, dz = p.z - head.z;
            return Math.atan2(dy, Math.hypot(dx, dz));
          });
          const we = elevs(wall), te = elevs(tray);
          return {
            wall: [Math.min(...we), Math.max(...we)],
            tray: [Math.min(...te), Math.max(...te)],
          };
        }""")
        assert elev is not None, elev
        assert elev['wall'][0] > elev['tray'][1], elev

        # 置中後牆重擺：先偏航再 center（只低頭時 head 位置／yaw 不變，probe 看不出）
        page.evaluate("""() => {
          const yaw = 30 * Math.PI / 180, pitch = 25 * Math.PI / 180;
          const sy = Math.sin(yaw / 2), cy = Math.cos(yaw / 2);
          const sp = Math.sin(pitch / 2), cp = Math.cos(pitch / 2);
          xrDevice.quaternion.set(sp * cy, sy * cp, -sy * sp, cp * cy);
        }""")
        _wait_frames(page, 5)
        _click_tray_id(page, 'center')
        _wait_frames(page, 10)
        after = page.evaluate('() => handle.probe.wallPose()')
        assert after is not None
        moved = math.dist(
            [tilted['position']['x'], tilted['position']['y'], tilted['position']['z']],
            [after['position']['x'], after['position']['y'], after['position']['z']],
        )
        assert moved > 0.001 or abs(after['yaw'] - tilted['yaw']) > 0.001, (tilted, after)

        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
        for _ in range(20):
            page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
            _wait_frames(page, 2)
            page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
            _wait_frames(page, 2)
        report = _gl_report(page)
        assert report['violations'] == 0, report

        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; window.__gl.frame = 0; }')
        page.wait_for_timeout(5000)
        playing = _gl_report(page)
        assert playing['canvas_uploads'] / 5.0 <= 1.2, playing['canvas_uploads']
        page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
        page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
        page.wait_for_timeout(2000)
        paused = _gl_report(page)
        assert paused['canvas_uploads'] == 0, paused
    finally:
        _assert_similar_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_similar_ended_and_notices(page, long_video):
    """e2e 8：播完出牆；空／500 字；auto 靜默；載入中；A 取消；播放後不彈。"""
    ctl = _install_similar_routes(page, long_video)
    try:
        _start_vr_similar(page, long_video, notice_ms=1500)
        _set_projection(page, '180')
        # 推到尾端 → similar 牆
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          v.currentTime = Math.max(0, (v.duration || 1) - 0.05);
        }""")
        page.wait_for_function("() => handle.state().wall.open === 'similar'", timeout=20000)
        assert page.evaluate('() => handle.state().tray.visible') is True

        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # 自動接段不彈：兩段 parts
        url = f'/api/gallery/video?path={quote(str(long_video), safe="")}'
        ctl2 = _install_similar_routes(page, long_video, video_parts={
            'parts': [{'url': url, 'token': ''}, {'url': url, 'token': ''}],
            'index': 0,
            'video_id': 7,
            'number': 'MULTI',
        })
        try:
            _start_vr_similar(page, long_video)
            page.wait_for_function('() => handle.state().partCount === 2', timeout=10000)
            page.evaluate("""() => {
              const v = document.querySelector('[data-vr-player]');
              v.currentTime = Math.max(0, (v.duration || 1) - 0.05);
            }""")
            page.wait_for_function('() => handle.state().partIndex === 1', timeout=15000)
            _wait_frames(page, 30)
            assert page.evaluate('() => handle.state().wall.open') is None
        finally:
            _assert_similar_accounted(ctl2)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # manual 空結果
        ctl_empty = _install_similar_routes(page, long_video, body=[])
        try:
            _start_vr_similar(page, long_video, notice_ms=1500)
            _ensure_tray_visible(page)
            _click_tray_id(page, 'similar')
            page.wait_for_function("() => handle.state().notice === '沒有相似片'", timeout=8000)
            assert page.evaluate('() => handle.state().wall.open') is None
        finally:
            _assert_similar_accounted(ctl_empty)
            page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # manual HTTP 500
        ctl_fail = _install_similar_routes(page, long_video, status=500)
        try:
            _start_vr_similar(page, long_video, notice_ms=1500)
            _ensure_tray_visible(page)
            _click_tray_id(page, 'similar')
            page.wait_for_function("() => handle.state().notice === '相似片載入失敗'", timeout=8000)
            assert page.evaluate('() => handle.state().wall.open') is None
        finally:
            _assert_similar_accounted(ctl_fail)
            page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # 延遲 >300ms → 載入中；期間按 A → 不開牆
        ctl_delay = _install_similar_routes(page, long_video, delay=True)
        try:
            _start_vr_similar(page, long_video, notice_ms=1500)
            _ensure_tray_visible(page)
            _click_tray_id(page, 'similar')
            page.wait_for_function("() => handle.state().notice === '載入中…'", timeout=5000)
            _press_button(page, 'right', 'a-button', 1)
            _press_button(page, 'right', 'a-button', 0)
            page.wait_for_function('() => handle.state().tray.visible === false', timeout=5000)
            _release_similar_gate(ctl_delay)
            page.wait_for_timeout(500)
            assert page.evaluate('() => handle.state().wall.open') is None
        finally:
            _release_similar_gate(ctl_delay)
            _assert_similar_accounted(ctl_delay)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # auto：播完後先按播放 → 牆不出現
        ctl_auto = _install_similar_routes(page, long_video, delay=True)
        try:
            _start_vr_similar(page, long_video, notice_ms=1500)
            page.evaluate("""() => {
              const v = document.querySelector('[data-vr-player]');
              v.currentTime = Math.max(0, (v.duration || 1) - 0.05);
            }""")
            page.wait_for_function('() => handle.state().time.paused === true', timeout=10000)
            page.evaluate("() => document.querySelector('[data-vr-player]').play()")
            page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)
            _release_similar_gate(ctl_auto)
            page.wait_for_timeout(500)
            assert page.evaluate('() => handle.state().wall.open') is None
            assert page.evaluate('() => handle.state().notice') is None
        finally:
            _release_similar_gate(ctl_auto)
            _assert_similar_accounted(ctl_auto)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

        # auto 空結果：不按播放、播完 → 空陣列 → 靜默且托盤仍可見
        ctl_auto_empty = _install_similar_routes(page, long_video, body=[])
        try:
            _start_vr_similar(page, long_video, notice_ms=1500)
            page.evaluate("""() => {
              const v = document.querySelector('[data-vr-player]');
              v.currentTime = Math.max(0, (v.duration || 1) - 0.05);
            }""")
            page.wait_for_function('() => handle.state().time.paused === true', timeout=10000)
            page.wait_for_function(
                "() => handle.state().wall.open === null && handle.state().notice === null",
                timeout=8000,
            )
            assert page.evaluate('() => handle.state().tray.visible') is True
            assert page.evaluate('() => handle.state().wall.open') is None
            assert page.evaluate('() => handle.state().notice') is None
        finally:
            _assert_similar_accounted(ctl_auto_empty)
            if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
                page.evaluate('handle.exit()')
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


def _release_stills_similar_gate(ctl):
    ctl['similar_delay'] = False
    for route in list(ctl['pending']):
        try:
            route.fulfill(json={'results': ctl['items']})
            ctl['similar_handled'] += 1
        except Exception:
            pass
    ctl['pending'].clear()


def _release_stills_parts_gate(ctl):
    """放行延遲中的 B parts；請求數＝處理數由 _assert_stills_accounted 驗。"""
    ctl['parts_delay'] = False
    for route in list(ctl['parts_pending']):
        try:
            route.fulfill(json={
                'success': True,
                'parts': [{'url': f"/api/gallery/video?path={ctl['b_token']}", 'token': ''}],
                'index': 0,
                'video_id': 4242,
                'user_rating': 0,
                'stills': list(ctl['b_stills']),
                'number': 'B-001',
            })
            ctl['parts_handled'] += 1
        except Exception:
            pass
    ctl['parts_pending'].clear()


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


def _assert_playing_still_click(page, *, label):
    """播放中點目標後：不暫停、牆仍 stills、時間前進。"""
    assert page.evaluate('() => handle.state().time.paused') is False, label
    assert page.evaluate('() => handle.state().wall.open') == 'stills', label
    t0 = page.evaluate('() => handle.state().time.current')
    _wait_frames(page, 20)
    assert page.evaluate('() => handle.state().time.paused') is False, label
    assert page.evaluate('() => handle.state().wall.open') == 'stills', label
    assert page.evaluate('() => handle.state().switch.phase') == 'idle', label
    t1 = page.evaluate('() => handle.state().time.current')
    assert t1 > t0, (label, t0, t1)


def _click_world_point(page, pt):
    right = _right_controller_index(page)
    assert pt is not None
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


def _tray_btn_box(page, button_id):
    return page.evaluate('(id) => handle.probe.trayBtn(id)', button_id)


def _assert_tray_btns_present_no_overlap(page, ids):
    boxes = []
    for i in ids:
        b = _tray_btn_box(page, i)
        assert b is not None, i
        assert page.evaluate('(id) => handle.probe.trayPoint(id)', i) is not None, i
        boxes.append((i, b))
    for a, (ia, ba) in enumerate(boxes):
        for ib, bb in boxes[a + 1:]:
            ax0, ay0, ax1, ay1 = ba['x'], ba['y'], ba['x'] + ba['w'], ba['y'] + ba['h']
            bx0, by0, bx1, by1 = bb['x'], bb['y'], bb['x'] + bb['w'], bb['y'] + bb['h']
            overlap = ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1
            assert not overlap, (ia, ib, ba, bb)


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


def _click_still_card(page, index):
    page.wait_for_function(
        '([id, i]) => handle.probe.wallCardPoint(id, i) != null',
        arg=['still', index], timeout=15000,
    )
    right = _right_controller_index(page)
    pt = page.evaluate('([id, i]) => handle.probe.wallCardPoint(id, i)', ['still', index])
    assert pt is not None, index
    _aim_right_at(page, right, pt)
    _wait_frames(page, 3)
    pt = page.evaluate('([id, i]) => handle.probe.wallCardPoint(id, i)', ['still', index])
    assert pt is not None, f'still[{index}] shifted'
    _aim_right_at(page, right, pt)
    _trigger(page, 1)
    _trigger(page, 0)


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


def test_vr_stills_mutex_ended_click_hover(page, long_video):
    """e2e 2：互斥／在飛取消／ended／180°／點劇照吞掉／hover 無高亮。"""
    ctl = _install_stills_routes(page, long_video, n_stills=18)
    try:
        _start_vr_stills(page, long_video)
        _set_projection(page, '180')
        _open_stills_wall(page)
        _wait_still_maps(page, 18)

        # 劇照 → 相似片 → 劇照
        _click_tray_id(page, 'similar')
        page.wait_for_function("() => handle.state().wall.open === 'similar'", timeout=15000)
        _open_stills_wall(page)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'

        # 在飛相似片延遲中按劇照 → 放行後仍 stills
        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)
    finally:
        _assert_stills_accounted(ctl)

    ctl_d = _install_stills_routes(page, long_video, n_stills=18, similar_delay=True)
    try:
        _start_vr_stills(page, long_video)
        _set_projection(page, '180')
        _ensure_tray_visible(page)
        _click_tray_id(page, 'similar')
        page.wait_for_function('() => window.handle && true', timeout=2000)
        page.wait_for_timeout(300)
        assert len(ctl_d['pending']) >= 1 or len(ctl_d['similar_received']) >= 1
        _open_stills_wall(page)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        _release_stills_similar_gate(ctl_d)
        _wait_frames(page, 30)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'

        # A：播放中點劇照中心／相鄰縫；牆外才暫停（ended 前驗，paused=False 才有鑑別力）
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          if (v.currentTime > (v.duration || 1) - 2) v.currentTime = 1;
          if (v.paused) v.play();
        }""")
        page.wait_for_function('() => handle.state().time.paused === false', timeout=10000)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'

        _click_still_card(page, 3)
        _assert_playing_still_click(page, label='center-still')

        # 同排相鄰中心中點（縫）：命中仍吞掉（still 或隱形 wall 底板）；state/probe 無命中 id 可讀
        p12 = page.evaluate("([id, i]) => handle.probe.wallCardPoint(id, i)", ['still', 12])
        p13 = page.evaluate("([id, i]) => handle.probe.wallCardPoint(id, i)", ['still', 13])
        assert p12 and p13
        mid = {
            'x': (p12['x'] + p13['x']) / 2,
            'y': (p12['y'] + p13['y']) / 2,
            'z': (p12['z'] + p13['z']) / 2,
        }
        _click_world_point(page, mid)
        _assert_playing_still_click(page, label='gap-mid')
        print('T11-GAP', {'p12': p12, 'p13': p13, 'mid': mid,
                          'note': 'no hit-id in state/probe; swallow proven by paused===false'})

        # 牆外：大幅向下，點一下應走 screen tap → 暫停
        _aim_right_dir(page, 0.0, -0.95, -0.05)
        _wait_frames(page, 5)
        miss_snap = page.evaluate("""() => ({
          trayHover: handle.state().tray.hover,
          wallHover: handle.state().wall.hover,
          wallOpen: handle.state().wall.open,
          paused: handle.state().time.paused,
        })""")
        assert miss_snap['paused'] is False
        _trigger(page, 1)
        _trigger(page, 0)
        page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
        print('T11-MISS', miss_snap)
        # 恢復播放，避免影響 ended
        page.evaluate("() => document.querySelector('[data-vr-player]').play()")
        page.wait_for_function('() => handle.state().time.paused === false', timeout=5000)

        # B：hover 前證明指到劇照——probe/state 無命中 id（pointers.state 只有 drawLine/Dot；
        # tray.hover 只記托盤）。以上一段「播放中點它不暫停」為命中證據。
        right = _right_controller_index(page)
        pt = page.evaluate('([id, i]) => handle.probe.wallCardPoint(id, i)', ['still', 2])
        _aim_right_at(page, right, pt)
        _wait_frames(page, 5)
        assert page.evaluate('() => handle.state().wall.hover') is None

        # 切 180°（已是 180：切 flat 再切回）仍 stills
        _set_projection(page, 'flat')
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        _set_projection(page, '180')
        assert page.evaluate('() => handle.state().wall.open') == 'stills'

        # ended 最後段：仍 stills、托盤可見
        page.evaluate("""() => {
          const v = document.querySelector('[data-vr-player]');
          v.currentTime = Math.max(0, (v.duration || 1) - 0.05);
        }""")
        page.wait_for_function('() => handle.state().time.paused === true', timeout=15000)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        assert page.evaluate('() => handle.state().tray.visible') is True
    finally:
        _release_stills_similar_gate(ctl_d)
        _assert_stills_accounted(ctl_d)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_stills_button_switch_and_gl(page, long_video):
    """e2e 3–4：鈕條件／checking 可用／commit 收牆；INV-U1／U3／U4；載入期每格上傳 ≤2。"""
    # 空 stills → 無鈕
    ctl_empty = _install_stills_routes(page, long_video, stills=[])
    try:
        _start_vr_stills(page, long_video)
        _ensure_tray_visible(page)
        page.wait_for_function('() => handle.state().work && Array.isArray(handle.state().work.stills)', timeout=10000)
        assert page.evaluate('() => handle.state().work.stills') == []
        assert page.evaluate("() => handle.probe.trayPoint('stills')") is None
        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)
    finally:
        _assert_stills_accounted(ctl_empty)

    ctl = _install_stills_routes(page, long_video, n_stills=18)
    _install_gl_recorder(page)
    try:
        _start_vr_stills(page, long_video)
        _set_projection(page, '180')
        _ensure_tray_visible(page)
        assert page.evaluate("() => handle.probe.trayPoint('stills')") is not None
        assert len(page.evaluate('() => handle.state().work.stills')) > 0

        # 載入 18 張期間影片播放不受影響（每格 image 上傳 ≤2＝UPLOAD_PER_FRAME_STILL）
        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; window.__gl.frame = 0; }')
        t_load0 = page.evaluate('() => handle.state().time.current')
        _open_stills_wall(page)
        _wait_still_maps(page, 18)
        load_report = _gl_report(page)
        by_frame_img = {}
        by_frame_all = {}
        for e in load_report['events']:
            if e['kind'] != 'upload':
                continue
            by_frame_all.setdefault(e['frame'], 0)
            by_frame_all[e['frame']] += 1
            if e.get('src') == 'image':
                by_frame_img.setdefault(e['frame'], 0)
                by_frame_img[e['frame']] += 1
        max_img = max(by_frame_img.values()) if by_frame_img else 0
        max_all = max(by_frame_all.values()) if by_frame_all else 0
        t_load1 = page.evaluate('() => handle.state().time.current')
        print('T11-LOAD_UPLOADS', {'max_image': max_img, 'max_all': max_all, 'img_frames': len(by_frame_img), 't0': t_load0, 't1': t_load1})
        assert t_load1 > t_load0, (t_load0, t_load1)
        assert max_img <= 2, (max_img, by_frame_img)

        # 有劇照時記 similar.x，供無劇照版面左移比較
        similar_x_with = _tray_btn_box(page, 'similar')['x']
        assert _tray_btn_box(page, 'proj180') is not None
        _assert_tray_btns_present_no_overlap(page, ['proj180', 'similar', 'stills'])

        # checking 期間仍可開關劇照
        b = path('b.mp4')
        sw = _install_switch_routes(page, b, delay_preflight=True, delay_body=True)
        # 後註冊優先：蓋過 switch 的 parts，延遲 B，commit 當下仍無新片 stills
        ctl['parts_delay'] = True
        ctl['b_stills'] = []
        ctl['rebind_parts']()
        page.evaluate('(p) => handle.switchTo({ path: p })', b)
        page.wait_for_function('() => handle.state().switch.phase === "checking"', timeout=10000)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        _click_tray_id(page, 'stills')  # close while checking
        page.wait_for_function('() => handle.state().wall.open === null', timeout=5000)
        _open_stills_wall(page)
        assert page.evaluate('() => handle.state().wall.open') == 'stills'
        assert page.evaluate('() => handle.state().switch.phase') == 'checking'

        # 放行 video → commit；B parts 仍閘住 → 鈕不在
        _release_gate(sw, 'preflight')
        page.wait_for_function('() => handle.state().switch.phase === "loading"', timeout=10000)
        _release_gate(sw, 'body')
        page.wait_for_function('() => handle.state().switch.phase === "idle"', timeout=20000)
        assert page.evaluate('() => handle.state().wall.open') is None
        page.wait_for_timeout(200)
        assert page.evaluate('() => handle.state().work.stills') == []
        assert page.evaluate("() => handle.probe.trayPoint('stills')") is None, 'parts 未回前不應有劇照鈕'
        assert len(ctl['parts_pending']) >= 1 or any(ctl['b_token'] in u for u in ctl['parts_received'])

        # 放行 B parts（stills:[]）→ 仍無鈕；similar／proj180 在且不重疊；similar 左移補位
        _release_stills_parts_gate(ctl)
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 4242', timeout=10000)
        assert page.evaluate('() => handle.state().work.stills') == []
        assert page.evaluate("() => handle.probe.trayPoint('stills')") is None
        assert page.evaluate("() => handle.probe.trayPoint('similar')") is not None
        assert page.evaluate("() => handle.probe.trayPoint('proj180')") is not None
        _assert_tray_btns_present_no_overlap(page, ['proj180', 'similar'])
        similar_x_without = _tray_btn_box(page, 'similar')['x']
        assert similar_x_without < similar_x_with, (similar_x_without, similar_x_with)
        print('T11-LAYOUT', {'similar_x_with': similar_x_with, 'similar_x_without': similar_x_without})

        # 再開有劇照的片路徑：重啟並帶 B 有劇照，供 GL 段
        page.evaluate('handle.exit()')
        page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)
    finally:
        _release_stills_parts_gate(ctl)
        _assert_stills_accounted(ctl)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')
            page.wait_for_function('() => !document.querySelector("[data-vr-player]")', timeout=5000)

    ctl2 = _install_stills_routes(page, long_video, n_stills=18, b_stills=['/t11-still/still-b.png'])
    _install_gl_recorder(page)
    try:
        _start_vr_stills(page, long_video)
        _set_projection(page, '180')
        _open_stills_wall(page)
        _wait_still_maps(page, 18)

        # INV-U1／U3／U4（牆開著）
        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; window.__gl.frame = 0; }')
        for _ in range(20):
            page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 1, 0)")
            _wait_frames(page, 2)
            page.evaluate("() => xrDevice.controllers.left.updateAxes('thumbstick', 0, 0)")
            _wait_frames(page, 2)
        report = _gl_report(page)
        assert report['violations'] == 0, report

        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; window.__gl.frame = 0; }')
        page.wait_for_timeout(5000)
        playing = _gl_report(page)
        assert playing['canvas_uploads'] / 5.0 <= 1.2, playing['canvas_uploads']
        page.evaluate("() => document.querySelector('[data-vr-player]').pause()")
        page.wait_for_function('() => handle.state().time.paused === true', timeout=5000)
        page.evaluate('() => { window.__gl.events = []; window.__gl.n = 0; }')
        page.wait_for_timeout(2000)
        paused = _gl_report(page)
        assert paused['canvas_uploads'] == 0, paused

        # 實景截圖（工頭匯出用）
        out = '/home/slive/.cache/openaver-run/224b-T11/stills-wall.png'
        page.screenshot(path=out)
        print('T11-SCREENSHOT', out)
    finally:
        _assert_stills_accounted(ctl2)
        if page.evaluate('() => !!window.handle && handle.state().phase !== "stopped"'):
            page.evaluate('handle.exit()')


def test_vr_similar_ended_preserves_wall_and_tray_pose(page, long_video):
    import math
    ctl = _install_similar_routes(page, long_video)
    try:
        _start_vr_similar(page, long_video)
        _set_projection(page, '180')
        _open_similar_wall(page)
        page.evaluate("""() => {
          const y = 25 * Math.PI / 360, p = 15 * Math.PI / 360;
          xrDevice.quaternion.set(Math.sin(p)*Math.cos(y), Math.sin(y)*Math.cos(p),
                                  -Math.sin(y)*Math.sin(p), Math.cos(y)*Math.cos(p));
        }""")
        _wait_frames(page, 5)
        before = page.evaluate('() => ({wall: handle.probe.wallPose(), tray: handle.probe.trayPose()})')
        page.evaluate("""() => { const v = document.querySelector('[data-vr-player]');
          v.currentTime = Math.max(0, v.duration - 0.05); }""")
        page.wait_for_function("() => document.querySelector('[data-vr-player]').ended", timeout=15000)
        _wait_frames(page, 5)
        after = page.evaluate('() => ({wall: handle.probe.wallPose(), tray: handle.probe.trayPose()})')
        assert page.evaluate('() => handle.state().wall.open') == 'similar'
        assert math.dist([before['tray']['normalDir'][k] for k in 'xyz'],
                         [after['tray']['normalDir'][k] for k in 'xyz']) < 1e-6
        for name, key in [('wall', 'position'), ('tray', 'center')]:
            a, b = before[name][key], after[name][key]
            assert math.dist([a[k] for k in 'xyz'], [b[k] for k in 'xyz']) < 0.01, (name, before, after)
            for angle in ('yaw', 'pitch'):
                if angle in before[name]:
                    assert abs(before[name][angle] - after[name][angle]) < 1e-6
    finally:
        _assert_similar_accounted(ctl)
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
