import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;

const IMPORTMAP = {
    '@/settings/': 'pages/settings/',
    '@/shared/': 'shared/',
    '@/components/': 'components/',
    '@/search/': 'pages/search/',
    '@/showcase/': 'pages/showcase/',
    '@/scanner/': 'pages/scanner/',
};
const STATIC_JS_ROOT = pathToFileURL(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/',
).href;

const loaderCode = `
const IMPORTMAP = ${JSON.stringify(IMPORTMAP)};
const STATIC_JS_ROOT = ${JSON.stringify(STATIC_JS_ROOT)};
export async function resolve(specifier, context, nextResolve) {
    for (const [prefix, rel] of Object.entries(IMPORTMAP)) {
        if (specifier.startsWith(prefix)) {
            return nextResolve(STATIC_JS_ROOT + rel + specifier.slice(prefix.length), context);
        }
    }
    if (specifier.startsWith('@/')) {
        return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    }
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const { stateVideos } = await import('../state-videos.js');
const { stateLightbox } = await import('../state-lightbox.js');
const { stateActress } = await import('../state-actress.js');
const { stateBase, _setVideos, _setVideosReady } = await import('../state-base.js');
const { statePlace } = await import('../state-place.js');
const { stateReturn } = await import('../state-return.js');

globalThis.window.location = { pathname: '/showcase', search: '' };
globalThis.window.history = { replaceState() {} };
globalThis.document = {
    querySelector: () => null,
    querySelectorAll: () => [],
    body: { classList: { add() {}, remove() {} } },
};

const scrolls = [];
const raf = [];
globalThis.window.innerHeight = 800;
globalThis.window.scrollY = 0;
globalThis.window.scrollTo = (a, b) => {
    const y = typeof a === 'object' ? a.top : b;
    scrolls.push(y);
    window.scrollY = y;
};
globalThis.requestAnimationFrame = (fn) => raf.push(fn);

async function flush() {
    await new Promise((r) => setImmediate(r));
    raf.splice(0).forEach((fn) => fn());
}

function makeVideos() {
    return [1, 2, 3, 4, 5, 6].map((i) => ({
        path: `file:///lib/v${i}.mp4`,
        number: `TEST-00${i}`,
        title: `Video ${i}`,
        release_date: `2024-01-0${i}`,
        maker: 'M',
        tags: 'A, B',
    }));
}

function makeComponent(overrides = {}) {
    scrolls.length = 0;
    raf.length = 0;
    window.scrollY = 0;
    const base = stateBase.call({ $persist: (o) => ({ as: () => o }) });
    const c = Object.assign({}, base, stateVideos(), statePlace(), stateLightbox(), stateActress(), stateReturn(), {
        mode: 'table',
        sort: 'date',
        order: 'asc',
        page: 1,
        perPage: 10,
        pills: [],
        search: '',
        showFavoriteActresses: false,
        $nextTick: (fn) => fn(),
        _reconcileHeroCard() {},
        saveState() {},
        _placeCards() {
            return this.paginatedVideos.map((v, i) => ({
                getBoundingClientRect: () => ({ top: i * 100 + 50 - window.scrollY, height: 90 }),
            }));
        },
    }, overrides);
    const videos = makeVideos();
    _setVideos(videos);
    _setVideosReady(true);
    c.applyFilterAndSort();
    c._returnSync();
    return { c, videos };
}

function click(c, value, dim) {
    c.searchFromMetadata(value, dim);
    if (c.lightboxCloseTimer) { clearTimeout(c.lightboxCloseTimer); c.lightboxCloseTimer = null; }
}

test('return point is captured only on the none-to-some change', async () => {
    const { c } = makeComponent({ perPage: 10 });
    window.scrollY = 150;
    c.addPill('maker', 'M');
    await flush();
    window.scrollY = 350;
    c.addPill('tag', 'A');
    c.removePill('tag', 'A');
    c.removePill('maker', 'M');
    await flush();
    assert.equal(window.scrollY, 150);
});

test('clearing filters restores the origin on its current page or the old page top', async () => {
    {
        const { c, videos } = makeComponent({ perPage: 2 });
        const v2 = videos[1];
        window.scrollY = 100;
        c.addPill('maker', 'M');
        c.toggleOrder();
        c.removePill('maker', 'M');
        await flush();
        assert.equal(c.page, 3);
        assert.ok(c.paginatedVideos.some((v) => v.path === v2.path));
    }
    {
        const { c, videos } = makeComponent({ perPage: 2 });
        const v2 = videos[1];
        window.scrollY = 100;
        c.addPill('maker', 'M');
        _setVideos(videos.filter((v) => v.path !== v2.path));
        window.scrollY = 500;
        c.removePill('maker', 'M');
        await flush();
        assert.equal(c.page, 1);
        assert.equal(window.scrollY, 0);
    }
});

test('a superseded restore never scrolls and toTop does not stick', async () => {
    {
        const { c } = makeComponent({ perPage: 10 });
        window.scrollY = 150;
        c.addPill('maker', 'M');
        await flush();
        c.removePill('maker', 'M');
        c.toggleOrder();
        scrolls.length = 0;
        await flush();
        assert.deepEqual(scrolls, []);
    }
    {
        const { c } = makeComponent({ perPage: 10 });
        window.scrollY = 300;
        click(c, 'M', 'maker');
        await flush();
        assert.equal(window.scrollY, 0);
        window.scrollY = 300;
        scrolls.length = 0;
        c.applyFilterAndSort();
        c.addPill('tag', 'B');
        await flush();
        assert.deepEqual(scrolls, []);
    }
});
