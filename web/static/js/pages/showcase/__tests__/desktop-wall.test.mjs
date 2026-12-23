// 227d-T3: 桌面 App 顯示偏好（mode / cardShape / infoVisible / actressSort / actressOrder）套用與寫回。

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

const { stateBase } = await import('../state-base.js');

const ACTRESS_SORTS = [
    'recent',
    'video_count',
    'name',
    'added_at',
    'age',
    'height',
    'cup',
    'random',
];

function restoreWith({ saved = {}, injected, search = '', config = { show_table_list: true } } = {}) {
    globalThis.window.location = { pathname: '/showcase', search };
    globalThis.window.history = { replaceState() {} };
    globalThis.window.__SHOWCASE_CONFIG__ = config;
    if (injected === undefined) {
        delete globalThis.window.__SHOWCASE_DESKTOP_WALL__;
    } else {
        globalThis.window.__SHOWCASE_DESKTOP_WALL__ = injected;
    }
    const c = stateBase.call({ $persist: (obj) => ({ as: () => obj }) });
    c._persistedShowcase = Object.assign({}, c._persistedShowcase, saved);
    c.restoreState();
    return c;
}

function installFetchSpy() {
    const calls = [];
    const orig = globalThis.fetch;
    globalThis.fetch = (url, opts) => {
        calls.push({ url, opts });
        return Promise.resolve();
    };
    return {
        calls,
        restore() {
            globalThis.fetch = orig;
        },
    };
}

test('desktop_wall_overrides_browser_record', () => {
    const injected = {
        mode: 'table',
        cardShape: 'poster',
        infoVisible: false,
        actressSort: 'cup',
        actressOrder: 'asc',
    };
    const saved = {
        mode: 'list',
        cardShape: 'cover',
        infoVisible: true,
        actressSort: 'name',
        actressOrder: 'desc',
        actressSortVersion: 1,
    };

    const overridden = restoreWith({ saved, injected });
    assert.equal(overridden.mode, 'table');
    assert.equal(overridden.cardShape, 'poster');
    assert.equal(overridden.infoVisible, false);
    assert.equal(overridden.actressSort, 'cup');
    assert.equal(overridden.actressOrder, 'asc');

    for (const sortKey of ACTRESS_SORTS) {
        const c = restoreWith({
            saved: {},
            injected: { ...injected, actressSort: sortKey },
        });
        assert.equal(c.actressSort, sortKey);
    }

    const urlWins = restoreWith({ saved, injected, search: '?mode=list' });
    assert.equal(urlWins.mode, 'list');

    const clamped = restoreWith({
        saved,
        injected: { ...injected, mode: 'table' },
        config: { show_table_list: false },
    });
    assert.equal(clamped.mode, 'grid');
});

test('desktop_wall_sends_only_from_desktop_and_only_on_change', () => {
    const spy = installFetchSpy();
    try {
        const saved = {
            mode: 'list',
            cardShape: 'poster',
            infoVisible: true,
            actressSort: 'age',
            actressOrder: 'asc',
            actressSortVersion: 1,
        };

        const fromNull = restoreWith({ saved, injected: null });
        const fromUndef = restoreWith({ saved, injected: undefined });
        for (const key of ['mode', 'cardShape', 'infoVisible', 'actressSort', 'actressOrder']) {
            assert.equal(fromNull[key], fromUndef[key]);
        }
        fromNull.saveState();
        fromNull.toggleInfo();
        fromUndef.saveState();
        fromUndef.toggleInfo();
        assert.equal(spy.calls.length, 0);

        const emptyDesktop = restoreWith({ saved: {}, injected: {} });
        assert.equal(spy.calls.length, 0);
        emptyDesktop.saveState();
        emptyDesktop.saveState();
        assert.equal(spy.calls.length, 1);
        assert.equal(spy.calls[0].url, '/api/config/desktop-wall');
        assert.equal(spy.calls[0].opts.method, 'PUT');
        assert.equal(spy.calls[0].opts.keepalive, true);
        assert.deepEqual(JSON.parse(spy.calls[0].opts.body), {
            mode: emptyDesktop.mode,
            cardShape: emptyDesktop.cardShape,
            infoVisible: false,
            actressSort: emptyDesktop.actressSort,
            actressOrder: emptyDesktop.actressOrder,
        });

        emptyDesktop.toggleInfo();
        assert.equal(spy.calls.length, 2);
        assert.equal(spy.calls[1].url, '/api/config/desktop-wall');
        assert.equal(spy.calls[1].opts.method, 'PUT');
        assert.equal(spy.calls[1].opts.keepalive, true);
        assert.deepEqual(JSON.parse(spy.calls[1].opts.body), {
            mode: emptyDesktop.mode,
            cardShape: emptyDesktop.cardShape,
            infoVisible: true,
            actressSort: emptyDesktop.actressSort,
            actressOrder: emptyDesktop.actressOrder,
        });

        spy.calls.length = 0;
        const full = {
            mode: 'table',
            cardShape: 'poster',
            infoVisible: false,
            actressSort: 'height',
            actressOrder: 'asc',
        };
        const alreadySynced = restoreWith({ saved: {}, injected: full });
        alreadySynced.saveState();
        assert.equal(spy.calls.length, 0);
    } finally {
        spy.restore();
    }
});
