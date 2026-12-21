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
from playwright.sync_api import TimeoutError as PlaywrightTimeout, sync_playwright
from core.path_utils import to_file_uri

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.e2e


@pytest.fixture(scope='module')
def server(tmp_path_factory):
    if not shutil.which('ffmpeg'):
        pytest.fail('ffmpeg missing')
    root = tmp_path_factory.mktemp('subtitles')
    data, library, home = (root / x for x in ('data', 'library', 'home'))
    for directory in (data, library, home):
        directory.mkdir()
    video = library / 'SOLO-001.mp4'
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi', '-i',
                    'testsrc=size=1000x562:rate=15', '-t', '6', '-c:v', 'libx264', '-pix_fmt',
                    'yuv420p', '-threads', '1', str(video)], check=True)
    for n in range(1, 6):
        shutil.copyfile(video, library / f'ABC-123-cd{n}.mp4')
    for stem, kinds in [('SOLO-001', ('srt', 'cht')), *[(f'ABC-123-cd{n}',
                          ('srt', 'cht') if n != 3 else ('srt',)) for n in (1, 2, 3, 5)]]:
        for kind in kinds:
            suffix = '.srt' if kind == 'srt' else '.cht.srt'
            text = 's-' + kind if stem == 'SOLO-001' else f'p{stem[-1]}-{kind}'
            (library / (stem + suffix)).write_text(f'1\n00:00:00,000 --> 00:00:05,900\n{text}\n')
    config = json.loads((REPO / 'web/config.default.json').read_text())
    config['gallery']['directories'] = [{'path': str(library), 'readonly': False, 'output_path': ''}]
    config['general'].update(server_mode=True, auto_check_update=False, tutorial_completed=True)
    for source in config.get('sources', []):
        source['enabled'] = False
    config['metatube']['enabled'] = False
    (data / 'config.json').write_text(json.dumps(config))
    from core.data_layout import _write_marker  # noqa: PLC2701
    from core.database import Video, VideoRepository, init_db
    _write_marker(data)
    db = data / 'openaver.db'
    init_db(db)
    VideoRepository(db).upsert_batch([Video(path=to_file_uri(str(library / f'ABC-123-cd{n}.mp4'), {}),
        number='ABC-123', title=f'cd{n}', size_bytes=10, mtime=1.0) for n in range(1, 6)])
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    assert port not in (8000, 8001, 8443)
    env = {**os.environ, 'HOME': str(home), 'TMPDIR': str(root), 'OPENAVER_DATA_DIR': str(data)}
    log = (root / 'server.log').open('wb')
    process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'web.app:app', '--host', '127.0.0.1',
                                '--port', str(port)], cwd=REPO, env=env, stdout=log, stderr=log)
    url = f'http://127.0.0.1:{port}'
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 30
        while True:
            try:
                opener.open(url + '/showcase', timeout=1).close()
                break
            except (OSError, urllib.error.URLError):
                if process.poll() is not None or time.monotonic() > deadline:
                    pytest.fail(f'server failed; inspect {root / "server.log"}')
                time.sleep(.2)
        yield url, library
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        log.close()


@pytest.fixture
def page(server):
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=True, chromium_sandbox=False,
                                    args=['--autoplay-policy=no-user-gesture-required'])
        page = browser.new_page(viewport={'width': 1000, 'height': 600})
        page.route('**/*', lambda r: r.continue_() if urlsplit(r.request.url).hostname == '127.0.0.1' else r.abort())
        yield page
        browser.close()


def open_video(page, server, name):
    url, library = server
    page.goto(url + '/api/gallery/player?path=' + quote(to_file_uri(str(library / name), {}), safe=''))
    page.wait_for_function("document.querySelector('video').readyState >= 1", timeout=10000)
    page.evaluate("document.querySelector('video').play()")


def cue(page, text):
    page.wait_for_function("text => [...document.querySelector('video').textTracks].some(t => t.mode === 'showing' && t.activeCues?.[0]?.text === text)", arg=text, timeout=10000)


def select_caption(page, y, expression):
    assert page.evaluate("document.visibilityState") == 'visible'
    page.bring_to_front()
    page.mouse.move(500, 300)
    page.evaluate('new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))')
    for x, yy in ((976, 534), (880, 439)) + (() if y is None else ((880, y),)):
        page.mouse.click(x, yy)
        page.wait_for_function("t => document.querySelector('video').currentTime >= t + 0.3", arg=page.evaluate("document.querySelector('video').currentTime"), timeout=3000)
    try:
        page.wait_for_function(expression, timeout=3000)
    except PlaywrightTimeout:
        modes = page.evaluate("[...document.querySelector('video').textTracks].map(t => [t.label,t.mode])")
        pytest.fail(f'Chrome 原生選單點擊沒有生效（座標漂移？）座標=(880,{y}) tracks={modes}')


def advance(page, n):
    page.evaluate("v => { v.currentTime = v.duration - 0.3; }", page.locator('video').element_handle())
    page.wait_for_function("n => {const v=document.querySelector('video'); return v.currentSrc.includes('cd'+n) && v.readyState >= 1}", arg=n, timeout=10000)


def click_part(page, i):
    assert page.evaluate("document.visibilityState") == 'visible'
    page.bring_to_front()
    box = page.locator('.oa-part').nth(i).bounding_box()
    assert box is not None
    x = box['x'] + box['width'] / 2
    y = box['y'] + box['height'] / 2
    page.mouse.move(x, y)
    page.wait_for_function(
        "([x, y, i]) => document.elementFromPoint(x, y) === document.querySelectorAll('.oa-part')[i]",
        arg=[x, y, i],
        timeout=3000,
    )
    page.mouse.click(x, y)


def wait_part(page, n, timeout=10000):
    page.wait_for_function(
        "n => {const v=document.querySelector('video'); return v.currentSrc.includes('cd'+n) && v.readyState >= 1}",
        arg=n,
        timeout=timeout,
    )


def active_index(page):
    assert page.locator('[aria-current]').count() == 1
    return int(page.locator('[aria-current="true"]').get_attribute('data-i'))


def advancing(page):
    t1 = page.evaluate("document.querySelector('video').currentTime")
    page.wait_for_timeout(500)
    t2 = page.evaluate("document.querySelector('video').currentTime")
    return t2 > t1


def assert_initial_parts(page):
    assert page.locator('.oa-part').count() == 5
    assert page.locator('.oa-part').all_inner_texts() == ['cd1', 'cd2', 'cd3', 'cd4', 'cd5']
    assert active_index(page) == 0


def failed_ui(page):
    assert page.evaluate("getComputedStyle(document.querySelector('video')).display") == 'none'
    hint_displays = page.evaluate(
        "['video-error-hint-network', 'video-error-hint-format'].map(id => getComputedStyle(document.getElementById(id)).display)"
    )
    assert sum(d != 'none' for d in hint_displays) == 1
    page.wait_for_function(
        "getComputedStyle(document.getElementById('oa-player-parts')).opacity === '1'",
        timeout=10000,
    )


def recovered_ui(page):
    assert page.evaluate("getComputedStyle(document.querySelector('video')).display") != 'none'
    hint_displays = page.evaluate(
        "['video-error-hint-network', 'video-error-hint-format'].map(id => getComputedStyle(document.getElementById(id)).display)"
    )
    assert all(d == 'none' for d in hint_displays)
    assert advancing(page)


def test_single_file_default_subtitle(page, server):
    open_video(page, server, 'SOLO-001.mp4')
    cue(page, 's-srt')
    assert page.evaluate("[...document.querySelector('video').textTracks].map(t => [t.label,t.mode])") == [['.srt', 'showing'], ['.cht', 'disabled']]


def test_multipart_subtitle_carry_over(page, server):
    open_video(page, server, 'ABC-123-cd1.mp4')
    assert page.evaluate("JSON.parse(document.querySelector('video').dataset.parts).length") == 5
    assert page.evaluate("JSON.parse(document.querySelector('video').dataset.subtitles).length") == 5
    cue(page, 'p1-srt')
    select_caption(page, 529, "[...document.querySelector('video').textTracks].some(t => t.label === '.cht' && t.mode === 'showing')")
    advance(page, 2)
    cue(page, 'p2-cht')
    advance(page, 3)
    cue(page, 'p3-srt')
    select_caption(page, None, "[...document.querySelector('video').textTracks].every(t => t.mode !== 'showing')")
    advance(page, 4)
    assert page.evaluate("document.querySelector('video').textTracks.length") == 0
    advance(page, 5)
    assert page.evaluate("document.querySelector('video').textTracks.length") == 2
    assert advancing(page)
    assert page.evaluate("[...document.querySelector('video').textTracks].every(t => t.mode === 'disabled')")


def test_multipart_part_buttons_jump_and_resume(page, server):
    open_video(page, server, 'ABC-123-cd1.mp4')
    page.bring_to_front()
    assert_initial_parts(page)

    click_part(page, 1)
    wait_part(page, 2)
    assert page.evaluate("document.querySelector('video').currentTime") < 1
    assert active_index(page) == 1

    page.wait_for_function("document.querySelector('video').currentTime >= 2", timeout=8000)
    t0 = page.evaluate("document.querySelector('video').currentTime")
    click_part(page, 1)
    page.wait_for_timeout(500)
    assert 'cd2' in page.evaluate("document.querySelector('video').currentSrc")
    assert page.evaluate("document.querySelector('video').currentTime") >= t0
    assert active_index(page) == 1

    advance(page, 3)
    assert active_index(page) == 2
    assert advancing(page)

    advance(page, 4)
    advance(page, 5)
    page.evaluate("v => { v.currentTime = v.duration - 0.3; }", page.locator('video').element_handle())
    page.wait_for_function("document.querySelector('video').ended === true", timeout=5000)
    page.wait_for_timeout(1500)
    assert page.evaluate("document.querySelector('video').ended") is True
    assert 'cd5' in page.evaluate("document.querySelector('video').currentSrc")
    assert active_index(page) == 4

    click_part(page, 4)
    page.wait_for_function(
        "() => { const v = document.querySelector('video'); return !v.ended && v.readyState >= 1; }",
        timeout=10000,
    )
    assert page.evaluate("document.querySelector('video').currentTime") < 1
    assert advancing(page)
    assert active_index(page) == 4

    click_part(page, 0)
    wait_part(page, 1)
    assert active_index(page) == 0

    click_part(page, 1)
    wait_part(page, 2)
    assert advancing(page)
    advance(page, 3)
    page.keyboard.press('Space')
    page.wait_for_function("document.querySelector('video').paused === true", timeout=10000)
    assert 'cd3' in page.evaluate("document.querySelector('video').currentSrc")
    assert active_index(page) == 2
    page.keyboard.press('Space')
    page.wait_for_function("document.querySelector('video').paused === false", timeout=10000)


def test_multipart_part_buttons_keep_subtitle_choice(page, server):
    open_video(page, server, 'ABC-123-cd1.mp4')
    page.bring_to_front()
    assert_initial_parts(page)

    cue(page, 'p1-srt')
    select_caption(page, 529, "[...document.querySelector('video').textTracks].some(t => t.label === '.cht' && t.mode === 'showing')")

    held = []
    hold = {'on': True}

    def handler(route):
        if hold['on']:
            held.append(route)
        else:
            route.continue_()

    page.route(lambda url: '/api/gallery/video?' in url and 'cd2' in url, handler)
    try:
        click_part(page, 1)
        page.wait_for_function(
            "() => { const v = document.querySelector('video'); return v.currentSrc.includes('cd2') && v.readyState === 0; }",
            timeout=10000,
        )
        click_part(page, 4)
    finally:
        hold['on'] = False
        for r in held:
            try:
                r.abort()
            except Exception:  # noqa: S110
                pass

    cue(page, 'p5-cht')
    assert page.evaluate("document.querySelector('video').textTracks.length") == 2
    assert page.evaluate("[...document.querySelector('video').textTracks].some(t => t.label === '.cht' && t.mode === 'showing')")
    assert active_index(page) == 4

    click_part(page, 1)
    cue(page, 'p2-cht')
    click_part(page, 2)
    cue(page, 'p3-srt')
    click_part(page, 1)
    cue(page, 'p2-srt')

    click_part(page, 2)
    cue(page, 'p3-srt')
    select_caption(page, None, "[...document.querySelector('video').textTracks].every(t => t.mode !== 'showing')")
    click_part(page, 3)
    wait_part(page, 4)
    assert page.evaluate("document.querySelector('video').textTracks.length") == 0
    click_part(page, 4)
    wait_part(page, 5)
    assert page.evaluate("document.querySelector('video').textTracks.length") == 2
    assert advancing(page)
    assert page.evaluate("[...document.querySelector('video').textTracks].every(t => t.mode === 'disabled')")


def test_multipart_part_buttons_recover_from_broken_part(page, server):
    state = {'broken': True}

    def handler(route):
        if state['broken']:
            route.fulfill(status=200, body=b'not-a-video', content_type='video/mp4')
        else:
            route.continue_()

    page.route(lambda url: '/api/gallery/video?' in url and 'cd2' in url, handler)
    open_video(page, server, 'ABC-123-cd1.mp4')
    page.bring_to_front()
    assert_initial_parts(page)

    click_part(page, 1)
    page.wait_for_function("document.querySelector('video').error !== null", timeout=10000)
    failed_ui(page)
    assert active_index(page) == 1

    click_part(page, 2)
    wait_part(page, 3)
    recovered_ui(page)
    assert active_index(page) == 2

    click_part(page, 1)
    page.wait_for_function("document.querySelector('video').error !== null", timeout=10000)
    failed_ui(page)

    state['broken'] = False
    click_part(page, 1)
    wait_part(page, 2)
    recovered_ui(page)
    assert 'cd2' in page.evaluate("document.querySelector('video').currentSrc")
    assert active_index(page) == 1
