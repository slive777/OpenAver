import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,n){if(s.startsWith('@/')) return n(${JSON.stringify(root)}+({'settings':'pages/settings','search':'pages/search','showcase':'pages/showcase','scanner':'pages/scanner'}[s.slice(2).split('/')[0]] || s.slice(2).split('/')[0])+s.slice(2+s.slice(2).split('/')[0].length),c); return n(s,c)}`)}`, import.meta.url);

async function withInitGlobals(fn) {
    const saved = new Map(['window', 'Alpine', 'fetch'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
    globalThis.window = { t: key => key, addEventListener() {}, __registerPage() {} };
    globalThis.Alpine = { store: () => ({}) };
    try { await fn(); } finally {
        for (const [key, descriptor] of saved) {
            if (descriptor) Object.defineProperty(globalThis, key, descriptor);
            else delete globalThis[key];
        }
    }
}
function makeFetchMockForInit(handlers) {
    let calls = 0;
    globalThis.fetch = async url => {
        if (url === '/api/actresses') return handlers[Math.min(calls++, handlers.length - 1)]();
        if (url === '/api/actress-aliases' || url === '/api/tag-aliases') return { ok: true, json: async () => ({ groups: [] }) };
        return { ok: true, json: async () => ({}) };
    };
    return () => calls;
}
const ok = () => ({ ok: true, json: async () => ({ success: true, actresses: [{ name: 'A' }] }) });
async function makeInitComponent(overrides = {}) {
    const base = await import('../state-base.js');
    const { stateActress } = await import('../state-actress.js');
    const { stateVideos } = await import('../state-videos.js');
    base._setActressesLoaded(false);
    base._actresses.length = 0;
    base._filteredActresses.length = 0;
    const c = Object.assign({}, base.stateBase.call({ $persist: obj => ({ as: () => obj }) }), stateVideos(), stateActress(), {
        restoreState() {}, _hsInit: () => Promise.resolve(), fetchVideos: async () => {},
        applyFilterAndSort() {}, updatePagination() {}, $nextTick() {}, $watch() {}, showToast() {},
        showFavoriteActresses: true, ...overrides,
    });
    return { c, base };
}
test('[T5-parallel-start] starts before videos finish', async () => withInitGlobals(async () => {
    const calls = makeFetchMockForInit([ok]);
    let release;
    const { c } = await makeInitComponent({ fetchVideos: () => new Promise(r => { release = r; }) });
    const p = c.init();
    assert.equal(c.actressLoading, true);
    assert.equal(c.actressError, '');
    assert.equal(calls(), 1);
    release(); await p;
    assert.equal(calls(), 1);
}));
test('[T5-no-retap] failure is not retried at end of init', async () => withInitGlobals(async () => {
    const calls = makeFetchMockForInit([() => ({ ok: false }), ok]);
    const { c, base } = await makeInitComponent({ fetchVideos: async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); } });
    await c.init();
    assert.equal(calls(), 1);
    assert.ok(c.actressError);
    assert.equal(base._actressesLoaded, false);
}));
for (const [label, fail] of [['http', () => ({ ok: false })], ['data', () => ({ ok: true, json: async () => ({ success: false }) })], ['throw', () => { throw new Error('failure'); }]]) {
    test(`[T5-error-exits] ${label}`, async () => withInitGlobals(async () => {
        makeFetchMockForInit([fail, ok]);
        const { c } = await makeInitComponent();
        await c.loadActresses();
        assert.ok(c.actressError);
        await c.loadActresses();
        assert.equal(c.actressError, '');
    }));
}
test('[T5-retry] clears error immediately and loads again', async () => withInitGlobals(async () => {
    let release;
    const calls = makeFetchMockForInit([() => ({ ok: false }), () => new Promise(r => { release = r; })]);
    const { c, base } = await makeInitComponent();
    await c.loadActresses();
    const p = c.retryLoadActresses();
    assert.equal(c.actressError, '');
    assert.equal(c.actressLoading, true);
    release(ok()); await p;
    assert.equal(calls(), 2);
    assert.equal(base._actresses.length, 1);
    assert.equal(c.actressError, '');
}));
