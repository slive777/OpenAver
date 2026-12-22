import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.localStorage = { getItem() { return null; }, removeItem() {} };
globalThis.window = globalThis;
window.t = (key) => key;
globalThis.document = { querySelector: () => null };
const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
const loader = `export async function resolve(s, c, next) {
    const m = {'@/showcase/':'pages/showcase/', '@/shared/':'shared/', '@/components/':'components/'};
    for (const [p, r] of Object.entries(m)) if (s.startsWith(p)) return next(${JSON.stringify(root)} + r + s.slice(p.length), c);
    return next(s, c);
}`;
register(`data:text/javascript,${encodeURIComponent(loader)}`, import.meta.url);
const base = await import('../state-base.js');
const { stateVideos } = await import('../state-videos.js');
const { stateHiddenSources } = await import('../state-hidden-sources.js');
const { versionsOf } = await import('../work-versions.js');
const videos = (n) => Array.from({ length: n }, (_, i) => ({ number: `ABC-${String(i).padStart(3, '0')}`, title: 'match', path: `/v/${i}.mp4`, src: i === 0 ? 0 : 1 }));
function setup(n = 35) {
    const items = videos(n);
    base._setAllVideos(items); base._setVideos(items); base._setFilteredVideos(items); base._setVideosReady(true);
    let url = '';
    window.location = { pathname: '/showcase', search: '' };
    window.history = { replaceState(_s, _t, u) { url = u; const parsed = new URL(u, 'http://localhost'); window.location.search = parsed.search; } };
    const c = Object.assign({}, base.stateBase.call({ $persist: (o) => ({ as: () => o }) }), stateVideos(), stateHiddenSources(), {
        mode: 'list', perPage: 10, page: 2, pills: [], search: '', sort: 'title', order: 'asc',
        $nextTick(fn) { fn(); }, _reconcileHeroCard() {},
    });
    return { c, url: () => url };
}
function synced(c, url, page) {
    assert.equal(c.page, page);
    assert.equal(c._persistedShowcase.page, page);
    assert.equal(new URL(url(), 'http://localhost').searchParams.get('page'), page === 1 ? null : String(page));
}
const response = (items) => ({ ok: true, json: async () => ({ success: true, videos: items, sources: [] }) });

test('wall_refilter_keeps_page', async () => {
    const { c, url } = setup();
    let stored = null;
    globalThis.localStorage = {
        getItem() { return stored; },
        setItem(_key, value) { stored = value; },
        removeItem() { stored = null; },
    };
    c._persistedShowcase = new Proxy({}, {
        set(target, key, value) { target[key] = value; localStorage.setItem('showcase_state', JSON.stringify(target)); return true; },
    });
    c.page = 1; c._syncPageState();
    assert.equal(localStorage.getItem('showcase_state') === null, true);
    c.page = 2;
    window.location.search = '?marker=keep';
    base._videos.pop();
    c.applyFilterAndSort();
    assert.equal(Object.hasOwn(c._persistedShowcase, 'sort'), false);
    assert.equal(Object.hasOwn(c._persistedShowcase, 'order'), false);
    assert.equal(Object.hasOwn(JSON.parse(localStorage.getItem('showcase_state')), 'sort'), false);
    assert.equal(Object.hasOwn(JSON.parse(localStorage.getItem('showcase_state')), 'order'), false);
    const params = new URL(url(), 'http://localhost').searchParams;
    assert.equal(params.has('sort'), false);
    assert.equal(params.has('order'), false);
    assert.equal(params.get('marker') === 'keep', true);
    synced(c, url, 2);
    c.page = 4;
    base._setVideos(videos(21));
    c.applyFilterAndSort();
    synced(c, url, 3);
    let release;
    const gate = new Promise((resolve) => { release = resolve; });
    const oldFetch = globalThis.fetch;
    globalThis.fetch = async () => { await gate; return response(videos(35)); };
    try {
        const pending = c._reloadWallKeepLightbox(null, {});
        c.page = 2;
        release();
        await pending;
        synced(c, url, 2);
        let releaseSearch;
        const searchGate = new Promise((resolve) => { releaseSearch = resolve; });
        globalThis.fetch = async () => { await searchGate; return response(videos(35)); };
        c.page = 3;
        const searching = c._reloadWallKeepLightbox(null, {});
        c.search = 'match'; c._animateFilter();
        releaseSearch();
        await searching;
        synced(c, url, 1);
    } finally { release(); globalThis.fetch = oldFetch; }
});

test('wall_condition_change_returns_first_page', async () => {
    const { c, url } = setup();
    c.page = 3;
    c.search = 'match';
    c._animateFilter();
    synced(c, url, 1);
    c.page = 3;
    c._hsSources = ['offline', 'online']; c._hsOfflineKeys = ['offline'];
    const oldFetch = globalThis.fetch;
    globalThis.fetch = async () => response([]);
    try { await c.hsSetHide(true); } finally { globalThis.fetch = oldFetch; }
    synced(c, url, 1);
    c.page = 3; c._heroCardReconcilePending = true;
    c.hideUnreachable = false; c._hsRefresh();
    c.hideUnreachable = true; c._hsRefresh({ resetPage: true, reorder: true });
    assert.equal(c.page, 1);
    c._heroCardReconcilePending = false;
    c.search = 'no match'; c.page = 3; c.applyFilterAndSort();
    synced(c, url, 1);
});

test('wall_load_failure_keeps_page', async () => {
    const { c, url } = setup();
    c.page = 3; c.totalPages = 4;
    const oldFetch = globalThis.fetch;
    globalThis.fetch = async () => ({ ok: false, status: 500 });
    try {
        await c.fetchVideos();
        c.updatePagination();
        assert.equal(c.page, 3);
        c.prevPage(); c.nextPage(); c.goToPage(1);
        assert.equal(c.page, 3);
        globalThis.fetch = async () => response(videos(35));
        await c.retry();
        synced(c, url, 3);
    } finally { globalThis.fetch = oldFetch; }
});

test('T3-226a 非預設版本的封面記號跨整牆重載保留', async () => {
    const { c } = setup(0);
    const makeItem = () => ({
        number: 'ABC-001',
        title: 'default',
        path: '/v/a-default.mp4',
        cover_url: '/c?p=a-default',
        versions: [
            { number: 'ABC-001', title: 'default', path: '/v/a-default.mp4', cover_url: '/c?p=a-default' },
            { number: 'ABC-001', title: 'alt', path: '/v/a-alt.mp4', cover_url: '/c?p=a-alt' },
        ],
    });
    const oldFetch = globalThis.fetch;
    globalThis.fetch = async () => response([makeItem()]);
    try {
        await c.fetchVideos();
        const firstWork = base._allVideos[0];
        const firstAlt = versionsOf(firstWork)[1];
        firstAlt._coverRequested = true;
        firstAlt._imgLoaded = true;

        await c.fetchVideos();
        const nextWork = base._allVideos[0];
        assert.notEqual(nextWork, firstWork);
        const nextAlt = versionsOf(nextWork)[1];
        assert.equal(nextAlt._coverRequested, true);
        assert.equal(nextAlt._imgLoaded, true);
    } finally {
        globalThis.fetch = oldFetch;
        base._setAllVideos([]);
        base._setVideos([]);
        base._setFilteredVideos([]);
    }
});
