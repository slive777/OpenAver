"""同一拍起點已寫、播完無殘值。"""
import io
import json
import pytest
from PIL import Image
from playwright.sync_api import expect
from tests.e2e._lightbox_layout_server import REPO, serve  # noqa: PLC2701
pytestmark = pytest.mark.e2e
HOST = '[x-data="showcase"]'
SEARCH = '.search-container'
ROOT = '.showcase-lightbox'
SROOT = '.showcase-lightbox:not(.wishlist-lightbox)'
VIDEO = '.showcase-grid .av-card-preview[data-flip-id]:not(.hero-card)'
CONTENT = '.showcase-lightbox .lightbox-content'
SCONTENT = SROOT + ' .lightbox-content'
FAKE_ES = r'''(() => {
  function EventSource(url) {
    this.url = String(url); this.onmessage = null;
    this.close = () => {}; this.addEventListener = () => {}; this.removeEventListener = () => {};
    if (this.url.indexOf('/api/search') !== -1) window.__es = this;
  }
  window.EventSource = EventSource;
  window.__feed = (ev) => { const es = window.__es; if (es && typeof es.onmessage === 'function') es.onmessage({data: JSON.stringify(ev)}); };
})();'''
PACK = r'''const sel = '.showcase-grid .av-card-preview[data-flip-id]:not(.hero-card)';
const pack = () => [...document.querySelectorAll(sel)].map(el => {
    const rect = el.getBoundingClientRect();
    return {id: el.getAttribute('data-flip-id'), num: (el.textContent.match(/FLOW-\d{3}/) || [''])[0],
        op: getComputedStyle(el).opacity, left: rect.left, top: rect.top,
        inView: rect.width > 0 && rect.top < innerHeight && rect.bottom > 0};
});'''
@pytest.fixture(scope='module')
def server_url(tmp_path_factory):
    from core.database import init_db
    work = tmp_path_factory.mktemp('motion_same_beat')
    home, data, library = (work / name for name in ('home', 'data', 'lib'))
    for directory in (home, data, library):
        directory.mkdir()
    init_db(data / 'openaver.db')
    for i in range(1, 7):
        number, folder = f'FLOW-{i:03d}', library / f'FLOW-{i:03d}'
        folder.mkdir()
        (folder / f'{number}.mp4').write_bytes(bytes([1]) * 2048)
        Image.new('RGB', (640, 427), 'green').save(folder / f'{number}-fanart.jpg')
        (folder / f'{number}.nfo').write_text(f'<movie><title>{number}</title><num>{number}</num></movie>', encoding='utf-8')
    config = json.loads((REPO / 'web/config.default.json').read_text(encoding='utf-8'))
    config['gallery']['directories'] = [{'path': str(library), 'readonly': False, 'output_path': ''}]
    config['scraper']['external_manager'] = 'jellyfin'
    for source in config.get('sources', []):
        source['enabled'] = False
    for key in config.get('source_links', {}):
        config['source_links'][key] = False
    config['metatube']['enabled'] = False
    config['general']['tutorial_completed'] = True
    (data / '.layout.json').write_text(json.dumps({'version': 1, 'complete': True}))
    (data / 'config.json').write_text(json.dumps(config, ensure_ascii=False), encoding='utf-8')
    with serve(home, data, work) as url:
        yield url
def errors_for(page):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' and not (
        msg.text.startswith('Failed to load resource') and '/api/actress-aliases/' in msg.location.get('url', '')) else None)
    return errors
@pytest.fixture
def stage(page, server_url):
    page.set_viewport_size({'width': 1600, 'height': 900})
    page.emulate_media(reduced_motion='no-preference')
    errors = errors_for(page)
    buf = io.BytesIO()
    Image.new('RGB', (8, 8), 'blue').save(buf, format='PNG')
    blob = buf.getvalue()
    def route(incoming):
        url = incoming.request.url
        if url.startswith(('https://fonts.googleapis.com/', 'https://fonts.gstatic.com/')):
            return incoming.fulfill(body='', content_type='text/css')
        if url.startswith(('http://', 'https://')) and not url.startswith(server_url + '/'):
            return incoming.abort()
        path = url.split('?')[0]
        if path.endswith('/api/client-log'):
            return incoming.fulfill(status=204, body='')
        if any(part in path for part in ('/api/proxy-image', '/api/actresses/photo/', '/api/wishlist/cover')):
            return incoming.fulfill(body=blob, content_type='image/png')
        return incoming.continue_()
    page.route('**/*', route)
    return page, server_url, errors
def visible(page):
    page.bring_to_front()
    assert page.evaluate('document.visibilityState') == 'visible'
def ready(page, card=VIDEO):
    expect(page.locator(card).first).to_be_visible()
    page.wait_for_function('''card => { const img = document.querySelector(card)?.querySelector('img');
        return img && img.complete && img.naturalWidth > 0; }''', arg=card)
def open_wall(page, url):
    page.goto(url + '/showcase?sort=number&order=asc')
    visible(page)
    ready(page)
def settled(page, root, host):
    page.wait_for_function('''([root, host]) => {
        const el = document.querySelector(root), data = Alpine.$data(document.querySelector(host));
        return el && el.classList.contains('show') && !el.classList.contains('gsap-animating') && data._lightboxAnimating !== true;
    }''', arg=[root, host])
def lightbox_beat(page, host, content):
    return page.evaluate('''async ([host, content]) => {
        const before = document.querySelector(content).textContent;
        const data = Alpine.$data(document.querySelector(host));
        await data.nextLightboxVideo();
        for (let i = 0; i < 8; i++) await Promise.resolve();
        const el = document.querySelector(content);
        return {before, text: el.textContent, opacity: getComputedStyle(el).opacity};
    }''', [host, content])
def arm_wall(page, per_page):
    page.evaluate('''([host, perPage]) => {
        const data = Alpine.$data(document.querySelector(host));
        data.perPage = perPage; data.page = 1; data.sort = 'num'; data.order = 'asc'; data.onSortChange();
    }''', [HOST, per_page])
    page.wait_for_function(r'''perPage => {
        const cards = [...document.querySelectorAll('.showcase-grid .av-card-preview[data-flip-id]:not(.hero-card)')];
        const nums = cards.map(el => (el.textContent.match(/FLOW-\d{3}/) || [''])[0]);
        return cards.length === Math.min(perPage, 6) && nums[0] === 'FLOW-001' && nums.join() === nums.slice().sort().join()
            && cards.every(el => el.style.transform === '' && el.style.opacity === '');
    }''', arg=per_page)
def cards_beat(page, call):
    return page.evaluate('async () => {' + PACK + f'''
        const before = pack();
        Alpine.$data(document.querySelector({json.dumps(HOST)})).{call};
        for (let i = 0; i < 8; i++) await Promise.resolve();
        return {{before, after: pack()}};
    }}''')
def fresh_of(beat):
    known = {row['id'] for row in beat['before']}
    return [row for row in beat['after'] if row['inView'] and row['id'] not in known]

def test_same_beat_wall_lightbox_switch(stage):
    page, url, errors = stage
    open_wall(page, url)
    page.locator(VIDEO).first.click(position={'x': 20, 'y': 20})
    settled(page, ROOT, HOST)
    beat = lightbox_beat(page, HOST, CONTENT)
    assert 'FLOW-002' in beat['text'] and 'FLOW-002' not in beat['before'], beat
    assert beat['opacity'] == '0', beat
    settled(page, ROOT, HOST)
    inline = page.locator(CONTENT).evaluate('el => ({opacity: el.style.opacity, transform: el.style.transform})')
    assert inline == {'opacity': '', 'transform': ''}, inline
    assert not errors, errors

def test_same_beat_wall_page_change(stage):
    page, url, errors = stage
    open_wall(page, url)
    arm_wall(page, 2)
    fresh = fresh_of(cards_beat(page, 'nextPage()'))
    assert [row['num'] for row in fresh] == ['FLOW-003', 'FLOW-004'], fresh
    assert all(row['op'] == '0' for row in fresh), fresh
    assert not errors, errors
def _near(left, right):
    return abs(left['left'] - right['left']) <= 2 and abs(left['top'] - right['top']) <= 2

@pytest.mark.parametrize('kind', ['replace', 'flip'])
def test_same_beat_wall_sort(stage, kind):
    page, url, errors = stage
    open_wall(page, url)
    arm_wall(page, 2 if kind == 'replace' else 120)
    beat = cards_beat(page, 'toggleOrder()')
    before, after = beat['before'], beat['after']
    before_nums = [row['num'] for row in before]
    after_nums = [row['num'] for row in after]
    assert before_nums[0] == 'FLOW-001' and before_nums == sorted(before_nums), beat
    if kind == 'replace':
        fresh = fresh_of(beat)
        assert after_nums == ['FLOW-006', 'FLOW-005'] and fresh, beat
        assert all(row['op'] == '0' for row in fresh), beat
    else:
        assert after_nums == list(reversed(before_nums)), beat
        by_id = {row['id']: row for row in before}
        viewed = [row for row in after if row['inView']]
        assert viewed and all(_near(row, by_id[row['id']]) for row in viewed), beat
        page.wait_for_function('''() => [...document.querySelectorAll('.showcase-grid .av-card-preview[data-flip-id]:not(.hero-card)')].every(el => el.style.transform === '')''')
        final_view = [row for row in page.evaluate('() => {' + PACK + 'return pack(); }') if row['inView']]
        before_view = [row for row in before if row['inView']]
        assert len(final_view) == len(before_view) >= 1
        assert all(_near(row, old) for row, old in zip(final_view, before_view, strict=True)), (before_view, final_view)
        moved = max(((row['left'] - by_id[row['id']]['left']) ** 2 + (row['top'] - by_id[row['id']]['top']) ** 2) ** 0.5 for row in final_view)
        assert moved > 10, moved
    assert not errors, errors

@pytest.mark.parametrize('mode', ['table', 'grid'])
def test_same_beat_wall_mode_switch(stage, mode):
    page, url, errors = stage
    open_wall(page, url)
    if mode == 'grid':
        page.evaluate('host => Alpine.$data(document.querySelector(host)).switchMode("table")', HOST)
        expect(page.locator('.showcase-table-wrapper')).to_have_css('opacity', '1')
    beat = page.evaluate('''async ([host, mode]) => {
        const sel = mode === 'table' ? '.showcase-table-wrapper' : '.showcase-grid';
        const data = Alpine.$data(document.querySelector(host));
        data.switchMode(mode);
        for (let i = 0; i < 8; i++) await Promise.resolve();
        const el = document.querySelector(sel);
        return {present: !!el, mode: data.mode, text: el ? el.textContent : '', opacity: el ? getComputedStyle(el).opacity : null};
    }''', [HOST, mode])
    assert beat['present'] and beat['mode'] == mode and 'FLOW-001' in beat['text'], beat
    assert beat['opacity'] == '0', beat
    assert not errors, errors
def result_item(index):
    number = f'E2E-{index + 1:03d}'
    return {'type': 'result-item', 'slot': index, 'data': {
        'number': number, 'title': f'夾具影片 {index + 1}', 'actors': ['女優あおい'], 'tags': [], 'date': '2020-01-01',
        'duration': 120, 'maker': '片商', 'cover': f'https://img.e2e.invalid/{number}.jpg', 'preview_cover_url': '',
        'sample_images': [], 'source': 'e2e', 'url': f'https://e2e.invalid/{index + 1}'}}
def feed(page, url):
    page.add_init_script(FAKE_ES)
    page.goto(url + '/search')
    visible(page)
    page.fill('#searchQuery', 'あおい')
    page.click('#btnSubmit')
    page.wait_for_function('() => typeof window.__es?.onmessage === "function"')
    seed = {'type': 'seed', 'mode': 'keyword', 'total': 4, 'slots': [f'E2E-{i:03d}' for i in range(1, 5)]}
    done = {'type': 'result-complete', 'total': 4, 'has_more': False, 'actress_profile': None}
    page.evaluate('(events) => { events.forEach(ev => window.__feed(ev)); }', [seed, *[result_item(i) for i in range(4)], done])

def test_same_beat_search_lightbox_switch(stage):
    page, url, errors = stage
    feed(page, url)
    page.wait_for_function('''() => Alpine.$data(document.querySelector('.search-container')).stagingVisible === false
        && document.querySelectorAll('.search-grid .av-card-preview:not(.hero-card)').length === 4''')
    page.locator('.search-grid .av-card-preview:not(.hero-card)').first.click(position={'x': 20, 'y': 20})
    settled(page, SROOT, SEARCH)
    beat = lightbox_beat(page, SEARCH, SCONTENT)
    assert 'E2E-002' in beat['text'] and 'E2E-002' not in beat['before'], beat
    assert beat['opacity'] == '0', beat
    assert not errors, errors

def test_stream_cards_clean_and_hoverable(stage):
    page, url, errors = stage
    feed(page, url)
    page.wait_for_function('''() => {
        const data = Alpine.$data(document.querySelector('.search-container'));
        const cards = [...document.querySelectorAll('.search-grid [data-slot]')];
        return data.stagingVisible === false && cards.length === 4
            && cards.every(card => gsap.getTweensOf(card).every(tween => tween.progress() === 1));
    }''')
    inline = page.evaluate('''() => [...document.querySelectorAll('.search-grid [data-slot]')].map(el => ({
        transform: el.style.transform, opacity: el.style.opacity, num: el.textContent}))''')
    assert all(f'E2E-00{i}' in row['num'] for i, row in enumerate(inline, 1)), inline
    assert all(row['transform'] == '' and row['opacity'] == '' for row in inline), inline
    box = page.locator('.search-grid .av-card-preview[data-slot]').first.bounding_box()
    page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
    page.wait_for_function('''() => Math.abs(new DOMMatrix(getComputedStyle(
        document.querySelector('.search-grid .av-card-preview[data-slot]')).transform).m42 + 4) < 0.5''', timeout=5000)
    assert not errors, errors
