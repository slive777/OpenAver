import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const store = new Map();
globalThis.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => { store.set(k, String(v)); },
    removeItem: (k) => { store.delete(k); },
};
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
let cards = [];
let scrolled = [];
globalThis.window = globalThis;
window.t = (key) => key;
window.location = { pathname: '/showcase', search: '', href: 'http://127.0.0.1/showcase' };
window.history = { replaceState() {} };
window.scrollY = 0;
window.scrollTo = (arg, y) => { scrolled.push(typeof arg === 'object' ? arg?.top : y); };
globalThis.document = {
    referrer: '',
    querySelector: () => null,
    querySelectorAll: () => cards,
};
globalThis.requestAnimationFrame = (fn) => fn();

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
const loader = `export async function resolve(s, c, next) {
    const m = {'@/showcase/':'pages/showcase/', '@/shared/':'shared/', '@/components/':'components/'};
    for (const [p, r] of Object.entries(m)) if (s.startsWith(p)) return next(${JSON.stringify(root)} + r + s.slice(p.length), c);
    return next(s, c);
}`;
register(`data:text/javascript,${encodeURIComponent(loader)}`, import.meta.url);

const base = await import('../state-base.js');
const { stateVideos } = await import('../state-videos.js');
const { stateActress } = await import('../state-actress.js');
const { statePlace } = await import('../state-place.js');
const { stateHiddenSources } = await import('../state-hidden-sources.js');

const makeCard = (top) => ({ getBoundingClientRect: () => ({ top, height: 200 }) });
const makeComp = (overrides = {}) => Object.assign(
    {},
    base.stateBase.call({ $persist: (o) => ({ as: () => o }) }),
    stateVideos(),
    stateActress(),
    statePlace(),
    { pills: [], search: '', actressSearch: '', actressPills: [], perPage: 90, $nextTick() {} },
    overrides,
);
const flush = () => new Promise((r) => setTimeout(r, 0));

test('place_random_same_order_after_return', async () => {
    let seed = 12345;
    const origRandom = Math.random;
    Math.random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 0x100000000; };
    try {
        // Video wall random
        store.clear();
        const videos = Array.from({ length: 12 }, (_, i) => ({ number: `V-${i}`, path: `/v/${i}.mp4` }));
        base._setAllVideos(videos);
        base._setVideos(videos);
        base._setVideosReady(true);
        cards = [makeCard(-120), makeCard(-30)];
        document.referrer = 'http://127.0.0.1/search';

        const v1 = makeComp({ sort: 'random', showFavoriteActresses: false });
        v1.applyFilterAndSort(false, { reorder: true });
        const vOrder1 = v1.paginatedVideos.map((v) => v.path);
        v1._placeArmed = true;
        v1._placeSave();

        const v2 = makeComp({ sort: 'random', showFavoriteActresses: false });
        v2._placeInit();
        v2.applyFilterAndSort(true);
        v2._placeApply();
        v2.updatePagination();
        assert.deepEqual(v2.paginatedVideos.map((v) => v.path), vOrder1);

        // Re-selecting sort still reshuffles
        v2.applyFilterAndSort(false, { reorder: true });
        assert.notDeepEqual(v2.paginatedVideos.map((v) => v.path), vOrder1);

        // Actress wall random
        store.clear();
        const actresses = Array.from({ length: 12 }, (_, i) => ({ name: `A-${i}` }));
        base._setActresses(actresses);
        base._setActressesLoaded(true);
        cards = [makeCard(-120), makeCard(-30)];

        const a1 = makeComp({ actressSort: 'random', showFavoriteActresses: true, _sortWithFlip: (fn) => fn() });
        a1.onActressSortChange();
        const aOrder1 = a1.paginatedActresses.map((a) => a.name);
        a1._placeArmed = true;
        a1._placeSave();

        // Reshuffle via another component so module-level rank map is wiped
        const aShuffle = makeComp({ actressSort: 'random', showFavoriteActresses: true, _sortWithFlip: (fn) => fn() });
        aShuffle.onActressSortChange();
        assert.notDeepEqual(aShuffle.paginatedActresses.map((a) => a.name), aOrder1);

        const a2 = makeComp({ actressSort: 'random', showFavoriteActresses: true, _sortWithFlip: (fn) => fn() });
        a2._placeInit();
        a2.applyActressFilterAndSort();
        assert.deepEqual(a2.paginatedActresses.map((a) => a.name), aOrder1);
    } finally {
        Math.random = origRandom;
    }
});

test('place_actress_wall_restores_then_unhides', async () => {
    store.clear();
    scrolled = [];
    window.scrollY = 0;
    document.referrer = 'http://127.0.0.1/search';
    const actresses = Array.from({ length: 6 }, (_, i) => ({ name: `Act-${i}`, recent_score: 100 - i }));
    base._setActresses(actresses);
    base._setActressesLoaded(true);
    base._setVideosReady(true);

    // Save mid-page position on page 2 (perPage: 2 -> Act-2, Act-3)
    cards = [makeCard(-150), makeCard(-40)];
    const c1 = makeComp({ showFavoriteActresses: true, actressSort: 'recent', perPage: 2, actressPage: 2 });
    c1.applyActressFilterAndSort();
    assert.deepEqual(c1.paginatedActresses.map((a) => a.name), ['Act-2', 'Act-3']);
    c1._placeArmed = true;
    c1._placeSave();

    // Exit 1: anchor found -> scrolls to original offset and unhides
    cards = [makeCard(0), makeCard(210)];
    const c2 = makeComp({ showFavoriteActresses: true, actressSort: 'recent', perPage: 2 });
    c2._placeInit();
    assert.equal(c2._placeHold, true);
    c2.applyActressFilterAndSort();
    c2._placeApply(Promise.resolve());
    await flush();
    assert.equal(c2.actressPage, 2);
    assert.equal(c2._placeHold, false);
    assert.equal(c2._placeArmed, true);
    assert.equal(scrolled.at(-1), 250);

    // Exit 2: actress missing / load failed -> unhides
    const c3 = makeComp({ showFavoriteActresses: true, actressSort: 'recent', perPage: 2 });
    c3._placeInit();
    assert.equal(c3._placeHold, true);
    base._setActressesLoaded(false);
    c3._placeApply(Promise.resolve());
    await flush();
    assert.equal(c3._placeHold, false);
    assert.equal(c3._placeArmed, true);

    // User pages before videos arrive -> their page wins, no jump back
    base._setActressesLoaded(true);
    base._setVideosReady(false);
    const c5 = makeComp({ showFavoriteActresses: true, actressSort: 'recent', perPage: 2 });
    c5._placeInit();
    c5.applyActressFilterAndSort();
    assert.equal(c5._placeHold, true);
    scrolled = [];
    c5.nextActressPage();
    assert.equal(c5._placeHold, false);
    base._setVideosReady(true);
    c5._placeApply(Promise.resolve());
    await flush();
    assert.equal(c5.actressPage, 3);
    assert.deepEqual(scrolled, [0]);   // only the pager's own scroll-to-top

    // Exit 3: videos load failed -> unhides immediately
    const c4 = makeComp({ showFavoriteActresses: true, actressSort: 'recent', perPage: 2 });
    c4._placeInit();
    assert.equal(c4._placeHold, true);
    base._setVideosReady(false);
    c4._placeApply(Promise.resolve());
    assert.equal(c4._placeHold, false);
});

// $watch 替身：值一變就同步回呼（Alpine 是下一個 microtask，仍早於任何網路回應）
function watch(key, cb) {
    let value = this[key];
    Object.defineProperty(this, key, { configurable: true, enumerable: true, get: () => value, set: (v) => { const changed = v !== value; value = v; if (changed) cb(v); } });
}

test('place_typing_or_hide_toggle_cancels_restore', async () => {
    store.clear();
    document.referrer = 'http://127.0.0.1/search';
    window.scrollY = 0;
    globalThis.fetch = async () => ({ ok: true, json: async () => ({ success: true }) });
    const videos = Array.from({ length: 6 }, (_, i) => ({ number: `V-${i}`, path: `/v/${i}.mp4`, src: i === 5 ? 1 : 0 }));
    base._setAllVideos(videos);
    base._setVideos(videos);
    base._setVideosReady(true);
    base._setActressesLoaded(false);
    const make = () => Object.assign(makeComp({ sort: 'num', order: 'asc', showFavoriteActresses: false, perPage: 2 }),
        stateHiddenSources(), { $watch: watch, _hsSources: ['d1', 'd2'], _hsOfflineKeys: ['d2'], _heroCardReconcilePending: true, perPage: 2, sort: 'num', order: 'asc' });

    cards = [makeCard(-150), makeCard(-40)];
    const c1 = make();
    c1.applyFilterAndSort(true);
    c1.page = 2;
    c1.updatePagination();
    c1._placeArmed = true;
    c1._placeSave();

    for (const userDoes of [(c) => c.hsSetHide(true), (c) => { c.search = 'V-'; }]) {
        const c = make();
        c._placeInit();
        c.applyFilterAndSort(true);
        scrolled = [];
        await userDoes(c);
        c._placeApply();
        await flush();
        assert.equal(c.page, 1);
        assert.deepEqual(scrolled, []);
    }
});
