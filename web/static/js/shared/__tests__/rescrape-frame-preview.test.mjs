import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
globalThis.window = globalThis;
window.t = k => k;
register(new URL('../../pages/search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const { rescrapeState } = await import('../state-rescrape.js');
const state = () => ({ ...rescrapeState(), rescrapeOpen: true, rescrapeEntryPoint: 'lightbox', rescrapeNumber: 'ABC-123', _rescrapeVideo: { path: '/media/A.mp4', number: 'ABC-123', title: 'old' }, rescrapePreview: { title: 'new', number: 'ABC-123' }, rescrapePreserveTitle: true, showToast() {}, refreshVideoData: async () => {} });
test('rescrapeConfirm frame source writes recognized number with preserve_title false', async () => {
    const s = state(); s.rescrapeFrame = { origin: 'modal', number: 'ABC-123' };
    let body; const old = fetch; globalThis.fetch = async (_u, o) => { body = JSON.parse(o.body); return { json: async () => ({ success: true }) }; };
    try { await s.rescrapeConfirm(); assert.equal(body.number, 'ABC-123'); assert.equal(body.preserve_title, false); } finally { globalThis.fetch = old; }
});
test('rescrapeCancelPreview routes by frame origin', () => {
    for (const origin of ['magnifier', 'modal', null]) {
        const s = state(); s.rescrapeStep = 'preview'; s.rescrapeFrame = origin ? { origin } : null;
        s.rescrapeCancelPreview(); assert.equal(s.rescrapeOpen, origin !== 'magnifier'); assert.equal(s.rescrapeStep, 'pick');
    }
});
test('rescrape preview writes the number and file it showed', async () => {
    const s = state(); s.rescrapePreview = null; s.rescrapeStep = 'pick';
    let release, body; const old = fetch;
    globalThis.fetch = async (url, opts) => {
        if (url.includes('/preview')) { await new Promise(r => { release = r; }); return { json: async () => ({ success: true, title: 'new', number: 'ABC-123' }) }; }
        body = JSON.parse(opts.body); return { json: async () => ({ success: true }) };
    };
    try {
        const p = s.rescrapeWithSource('auto'); s.rescrapeNumber = 'XYZ-999'; s.onRescrapeNumberInput(); release(); await p;
        assert.equal(s.rescrapeStep, 'preview'); assert.equal(s.rescrapeLoadingSource, null); s.currentLightboxVideo = { path: '/media/B.mp4' }; assert.equal(s.rescrapeTargetFilename(), 'A.mp4');
        await s.rescrapeConfirm(); assert.equal(body.number, 'ABC-123'); assert.equal(body.file_path, '/media/A.mp4');
        const t = state(); t.rescrapeStep = 'preview'; t.onRescrapeNumberInput(); assert.equal(t.rescrapeStep, 'pick'); assert.equal(t.rescrapePreview, null); body = null; await t.rescrapeConfirm(); assert.equal(body, null);
        clearTimeout(s.rescrapeCustomDebounce); clearTimeout(t.rescrapeCustomDebounce);
    } finally { globalThis.fetch = old; }
});
