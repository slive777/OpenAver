"""真 Chromium 與 IWER 的 VR 播放生命週期。

隔離資料與暫存使用 pytest tmp_path_factory；IWER 從 OPENAVER_IWER_DIR
讀取，預設為 ~/work-tmp/vr-e2e/。
"""
import importlib.util
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit
import subprocess

import pytest
from playwright.sync_api import sync_playwright

spec = importlib.util.spec_from_file_location('vr_player_helpers', Path(__file__).with_name('test_vr_player_e2e.py'))
helpers = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helpers)
pytestmark = pytest.mark.e2e
HTTP_URL = ''


@pytest.fixture(scope='module', autouse=True)
def isolated_server(tmp_path_factory):
    global HTTP_URL
    popen = subprocess.Popen
    def capture(args, **kwargs):
        global HTTP_URL
        HTTP_URL = f'http://127.0.0.1:{args[2]}'
        return popen(args, **kwargs)
    server = helpers.isolated_server.__wrapped__(tmp_path_factory)
    with patch.object(helpers.subprocess, 'Popen', capture):
        next(server)
    try:
        yield
    finally:
        next(server, None)


@pytest.fixture
def browser_page(isolated_server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=['--autoplay-policy=no-user-gesture-required'])
        context = browser.new_context(ignore_https_errors=True)
        context.add_init_script(script=helpers.IWER.read_text() + '''
          window.xrDevice = new IWER.XRDevice(IWER.metaQuest3);
          window.xrDevice.installRuntime({forceInstall:true});
          window.vrCalls = 0;
          const request = navigator.xr.requestSession.bind(navigator.xr);
          navigator.xr.requestSession = (...args) => { window.vrCalls++; return request(...args).then(session => { window.testSession = session; return session; }); };
        ''')
        page = context.new_page()
        page.route('**/*', lambda route: route.continue_() if urlsplit(route.request.url).hostname == '127.0.0.1' else route.abort())
        yield page
        context.close()
        browser.close()


def test_http_no_vr(browser_page):
    page = browser_page
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    video = {'path': str(helpers.ROOT / 'library' / 'a.mp4'), 'number': 'VR-001', 'title': 'VR demo', 'has_cover': False, 'cover_url': ''}
    page.route('**/api/showcase/videos?*', lambda route: route.fulfill(json={'success': True, 'videos': [video]}))
    page.goto(HTTP_URL + '/showcase', wait_until='networkidle')
    assert not page.locator('.btn-vr').is_visible()
    assert not any('vendor/three' in url or 'shared/vr/vr-player' in url for url in requests)
    with page.expect_popup() as popup:
        page.get_by_title(page.evaluate("t('showcase.action.play_video')")).last.click(force=True)
    assert '/api/gallery/player?' in popup.value.url


@pytest.mark.parametrize('entry', ['card', 'video_lightbox', 'actress_work', 'similar'])
def test_entry_four_ways(browser_page, entry):
    page = browser_page
    video = {'path': str(helpers.ROOT / 'library' / 'a.mp4'), 'number': 'VR-001', 'title': 'VR demo', 'has_cover': False, 'cover_url': '', 'actors': ['Test Actor']}
    page.route('**/api/showcase/videos?*', lambda route: route.fulfill(json={'success': True, 'videos': [video]}))
    page.route('**/api/similar-covers/by-number/**', lambda route: route.fulfill(json={'query_video': video, 'results': [video]}))
    page.goto(helpers.URL, wait_until='domcontentloaded')
    page.locator('.btn-vr').wait_for(state='visible')
    card_play = page.get_by_title(page.evaluate("t('showcase.action.play_video')")).last
    card_play.wait_for(state='attached')
    if entry == 'card':
        button = card_play
    else:
        card_play.locator('xpath=ancestor::div[contains(concat(" ", normalize-space(@class), " "), " av-card-preview ")][1]').click(force=True)
        page.locator('.showcase-lightbox.show').wait_for(state='visible')
        if entry == 'video_lightbox':
            button = page.locator('.showcase-lightbox button[aria-label]').filter(has=page.locator('i.bi-play-fill')).first
        elif entry == 'actress_work':
            page.evaluate("""v => { const s = Alpine.$data(document.querySelector('[x-data=showcase]'));
              s.currentLightboxActress = {name:'Test Actor'}; s.lbxApOpenCover(v); }""", video)
            button = page.locator('.lbx-ap-bar button').filter(has=page.locator('i.bi-play-fill'))
        else:
            page.locator('.lightbox-similar-btn').click(force=True)
            button = page.locator('.similar-play-button')
            button.wait_for(state='visible')
    button.click(force=True)
    page.wait_for_function('window.vrCalls === 1')
    assert page.locator('[data-vr-player]').count() == 1


def test_request_session_rejected(browser_page):
    page = browser_page
    page.add_init_script("navigator.xr.requestSession = () => { window.vrCalls++; return Promise.reject(new Error('denied')); }")
    video = {'path': str(helpers.ROOT / 'library' / 'a.mp4'), 'number': 'VR-001', 'title': 'VR demo', 'has_cover': False, 'cover_url': ''}
    page.route('**/api/showcase/videos?*', lambda route: route.fulfill(json={'success': True, 'videos': [video]}))
    page.goto(helpers.URL, wait_until='domcontentloaded')
    page.locator('.btn-vr').wait_for(state='visible')
    page.get_by_title(page.evaluate("t('showcase.action.play_video')")).last.click(force=True)
    toast = page.locator('.fluent-toast:visible')
    toast.wait_for(state='visible')
    assert page.url == helpers.URL
    assert toast.locator('span').inner_text() == page.evaluate("t('showcase.vr_player.fail_enter')")
    with page.expect_popup() as popup:
        toast.get_by_role('button', name=page.evaluate("t('showcase.vr.web_fallback')")).click()
    assert '/api/gallery/player?' in popup.value.url


def test_return_state(browser_page):
    page = browser_page
    video = {'path': str(helpers.ROOT / 'library' / 'a.mp4'), 'number': 'VR-001', 'title': 'VR demo', 'has_cover': False, 'cover_url': ''}
    videos = [dict(video, path=str(helpers.ROOT / 'library' / f'{i}.mp4'), number=f'VR-{i:03}') for i in range(40)]
    for item in videos:
        Path(item['path']).write_bytes(Path(video['path']).read_bytes())
    videos[0] = video
    page.route('**/api/showcase/videos?*', lambda route: route.fulfill(json={'success': True, 'videos': videos}))
    page.goto(helpers.URL, wait_until='domcontentloaded')
    page.locator('.btn-vr').wait_for(state='visible')
    page.locator('.btn-vr').click()
    page.evaluate('window.scrollTo(0, 400)')
    card = page.get_by_title(page.evaluate("t('showcase.action.play_video')")).last.locator(
        'xpath=ancestor::div[contains(concat(" ", normalize-space(@class), " "), " av-card-preview ")][1]'
    )
    card.scroll_into_view_if_needed()
    rect = card.bounding_box()
    page.mouse.move(rect['x'] + 20, rect['y'] + 20)
    page.wait_for_function("""card => {
        const r = card.getBoundingClientRect();
        const current = [r.x, r.y, r.width, r.height];
        const previous = window.__returnCardRect;
        window.__returnCardRect = current;
        if (!previous || !current.every((value, i) => value === previous[i])) return false;
        const target = document.elementFromPoint(r.left + 20, r.top + 20);
        if (!target || !card.contains(target)) return false;
        for (let el = target; el && el !== card; el = el.parentElement) {
            if (el.matches('button') || el.hasAttribute('@click.stop')) return false;
        }
        return true;
    }""", arg=card.element_handle(), timeout=10000)
    card.click(position={'x': 20, 'y': 20})
    page.locator('.showcase-lightbox.show').wait_for(state='visible')
    before = page.evaluate('''() => ({scroll: document.scrollingElement.scrollTop,
        pills: JSON.parse(JSON.stringify(Alpine.$data(document.querySelector('[x-data=showcase]')).pills))})''')
    assert before['scroll'] > 0 and any(p['dim'] == 'keyword' and p['value'] == 'VR' for p in before['pills'])
    page.locator('.showcase-lightbox button[aria-label]').filter(has=page.locator('i.bi-play-fill')).first.click(force=True)
    page.wait_for_function('window.testSession && document.querySelector("[data-vr-player]")')
    page.evaluate('window.testSession.end()')
    page.locator('[data-vr-player]').wait_for(state='detached')
    assert page.locator('.showcase-lightbox.show').is_visible()
    assert page.locator('.btn-vr').get_attribute('aria-pressed') == 'true'
    after = page.evaluate('''() => ({scroll: document.scrollingElement.scrollTop,
        pills: JSON.parse(JSON.stringify(Alpine.$data(document.querySelector('[x-data=showcase]')).pills))})''')
    assert after == before


def test_vr_pick_page_sync(browser_page):
    """頭盔點星後退出，卡與燈箱立刻是金星，不重整。"""
    page = browser_page
    video_path = str(helpers.ROOT / 'library' / 'a.mp4')
    video = {
        'path': video_path,
        'number': 'VR-001',
        'title': 'VR demo',
        'has_cover': False,
        'cover_url': '',
        'user_rating': 0,
        'actors': ['Test Actor'],
    }
    showcase_hits = {'n': 0}

    def on_showcase(route):
        showcase_hits['n'] += 1
        route.fulfill(json={'success': True, 'videos': [video]})

    page.route('**/api/showcase/videos?*', on_showcase)
    rating = helpers._install_user_rating_route(page)
    token = helpers.quote(video_path, safe='')

    def on_parts(route):
        route.fulfill(json={
            'success': True,
            'parts': [{'url': f'/api/gallery/video?path={token}', 'token': ''}],
            'index': 0,
            'video_id': 7,
            'user_rating': 0,
            'stills': [],
            'number': 'VR-001',
        })

    page.route('**/api/gallery/video/parts?*', on_parts)
    helpers._install_tray_canvas_hook(page)

    try:
        page.goto(helpers.URL, wait_until='domcontentloaded')
        page.locator('.btn-vr').wait_for(state='visible', timeout=15000)
        before_hits = showcase_hits['n']
        page.get_by_title(page.evaluate("t('showcase.action.play_video')")).last.locator(
            'xpath=ancestor::div[contains(concat(" ", normalize-space(@class), " "), " av-card-preview ")][1]'
        ).click(force=True)
        page.locator('.showcase-lightbox.show').wait_for(state='visible')
        page.locator('.showcase-lightbox button[aria-label]').filter(
            has=page.locator('i.bi-play-fill')
        ).first.click(force=True)
        page.wait_for_function('window.vrCalls === 1', timeout=20000)
        page.wait_for_function('() => document.querySelector("[data-vr-player]")', timeout=15000)
        page.wait_for_function("""() => {
          const v = document.querySelector('[data-vr-player]');
          return v && !v.paused && v.readyState >= 2;
        }""", timeout=20000)

        # 頁面以 importmap `@/shared/...` 載入；裸 `/static/js/...` 是另一份模組實例（見 DEVIATIONS）
        handle_info = page.evaluate("""async (p) => {
          const before = document.querySelectorAll('[data-vr-player]').length;
          const mod = await import('@/shared/vr/vr-player.js');
          window.handle = mod.playInVr({ path: p });
          const after = document.querySelectorAll('[data-vr-player]').length;
          const st = window.handle && window.handle.state ? window.handle.state() : null;
          return {
            path: st && st.path,
            phase: st && st.phase,
            videosBefore: before,
            videosAfter: after,
            sameInstance: before === 1 && after === 1,
          };
        }""", video_path)
        assert handle_info['sameInstance'] is True, handle_info
        assert handle_info['path'] == video_path or str(handle_info['path']).endswith('a.mp4'), handle_info

        page.wait_for_function('() => handle.state().tray && handle.state().tray.visible === true', timeout=20000)
        page.wait_for_function('() => handle.state().work && handle.state().work.video_id === 7', timeout=10000)
        helpers._ensure_tray_visible(page)
        helpers._click_tray_star(page)
        page.wait_for_function('() => handle.state().work.justGold === true', timeout=5000)
        page.evaluate('handle.exit()')
        page.locator('[data-vr-player]').wait_for(state='detached', timeout=10000)

        assert showcase_hits['n'] == before_hits
        page.wait_for_function("""() => {
          const card = document.querySelector('[data-pick-tier="gold"]');
          return !!card;
        }""", timeout=5000)
        mark = page.locator('[data-pick-tier="gold"] .pick-star-mark').first
        mark.wait_for(state='visible', timeout=5000)
        assert mark.is_visible()
        lb_star = page.locator('.showcase-lightbox button.pick-star')
        assert lb_star.get_attribute('aria-pressed') == 'true'
    finally:
        helpers._release_rating_gate(rating)
        helpers._assert_rating_accounted(rating)
        if page.evaluate('() => !!window.handle && handle.state && handle.state().phase !== "stopped"'):
            page.evaluate('() => { try { handle.exit(); } catch (e) {} }')


def test_viewport_metrics(browser_page):
    page = browser_page
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto(helpers.URL, wait_until='domcontentloaded')
    page.locator('.btn-vr').wait_for(state='visible')
    cdp = page.context.new_cdp_session(page)
    def measure(function):
        return cdp.send('Runtime.evaluate', {'expression': f'({function})()', 'returnByValue': True})['result']['value']
    desktop = measure('''() => {
      const b = document.querySelector('.btn-vr'), search = document.querySelector('.spotlight-search'),
        actions = document.querySelector('.search-actions-right'), main = document.querySelector('.main-content');
      const r = b.getBoundingClientRect(), s = search.getBoundingClientRect(), a = actions.getBoundingClientRect();
      return {left:r.left, right:r.right, searchRight:s.right, actionsRight:a.right,
        overlap:r.left < a.right && r.right > a.left && r.top < a.bottom && r.bottom > a.top,
        mainLeft:main.getBoundingClientRect().left, background:getComputedStyle(b).backgroundColor,
        shadow:getComputedStyle(b).boxShadow};
    }''')
    page.locator('.btn-vr').click()
    page.wait_for_timeout(500)
    active = measure("() => { const b = document.querySelector('.btn-vr'); return {background:getComputedStyle(b).backgroundColor, shadow:getComputedStyle(b).boxShadow}; }")
    assert desktop['left'] >= desktop['searchRight'] - 1 and not desktop['overlap'] and desktop['mainLeft'] <= 1
    assert (desktop['background'], desktop['shadow']) != (active['background'], active['shadow'])
    page.locator('.btn-vr').click()
    page.evaluate("Alpine.$data(document.querySelector('[x-data=showcase]')).showFavoriteActresses = true")
    page.wait_for_function("getComputedStyle(document.querySelector('.btn-vr')).display === 'none'")
    actress_display = page.locator('.btn-vr').evaluate('(b) => getComputedStyle(b).display')
    page.evaluate("Alpine.$data(document.querySelector('[x-data=showcase]')).showFavoriteActresses = false")
    page.locator('.btn-vr').wait_for(state='visible')
    measurements = {}
    for width in (1280, 800, 390):
        page.set_viewport_size({'width': width, 'height': 900})
        measurements[width] = measure('''() => {
          const footer = document.querySelector('.showcase-footer');
          const navbar = document.querySelector('.top-navbar');
          const main = document.querySelector('.main-content');
          const button = document.querySelector('.btn-vr');
          return {footerLeft: footer.getBoundingClientRect().left, sidebar: !!document.querySelector('.sidebar'),
                  navbar: getComputedStyle(navbar).display, paddingTop: getComputedStyle(main).paddingTop,
                  buttonHeight: button.getBoundingClientRect().height, toolbarTop: document.querySelector('.showcase-toolbar').getBoundingClientRect().top,
                  search: getComputedStyle(document.querySelector('.navbar-search-btn')).display};
        }''')
        page.screenshot(path=str(helpers.ROOT / f'vr-{width}.png'))
    print('CDP_METRICS', measurements)
    assert all(m['footerLeft'] == 0 and not m['sidebar'] for m in measurements.values())
    assert measurements[1280]['buttonHeight'] >= 44
    assert measurements[800]['navbar'] == 'none' and measurements[800]['paddingTop'] == '0px'
    assert measurements[800]['toolbarTop'] <= 24
    assert measurements[390]['search'] != 'none'
    hit = page.locator('.navbar-search-btn').evaluate('''b => { const r=b.getBoundingClientRect();
      const e=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2); return b === e || b.contains(e); }''')
    assert hit
    page.locator('.navbar-search-btn').click()
    assert page.evaluate("Alpine.store('ui').toolbarOpen")
    page.locator('.btn-vr').wait_for(state='visible')
    mobile = measure('''() => ({right:document.querySelector('.btn-vr').getBoundingClientRect().right,
      width:document.documentElement.clientWidth})''')
    assert mobile['right'] <= mobile['width']
    page.set_viewport_size({'width': 1280, 'height': 720})
    page.goto(HTTP_URL + '/showcase', wait_until='domcontentloaded')
    http = {'sidebar': page.locator('.sidebar').count(), 'button_visible': page.locator('.btn-vr').is_visible()}
    assert http['sidebar'] == 1 and not http['button_visible']
    print('CDP_EXTRA', {'desktop': desktop, 'active': active, 'actress_display': actress_display,
                        'mobile': mobile, 'mobile_search_hit': hit, 'http': http})
