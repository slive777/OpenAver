import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,n){return n(s.startsWith('@/showcase/') ? ${JSON.stringify(root)} + 'pages/' + s.slice(2) : s.startsWith('@/') ? ${JSON.stringify(root)} + s.slice(2) : s,c)}`)}`, import.meta.url);
const { stateLightbox } = await import('../state-lightbox.js');
const { stateLightboxPicker } = await import('../state-lightbox-picker.js');
const { stateLightboxMask } = await import('../state-lightbox-mask.js');
const { stateActress } = await import('../state-actress.js');
const { statePickTier } = await import('../state-pick-tier.js');
const { _actresses, _filteredActresses } = await import('../state-base.js');

function setup(t, a = { name: 'A', user_rating: 0 }) {
    const saved = new Map(['window', 'document', 'fetch', 'Alpine'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
    const calls = [], fill = [], ring = [], kill = [], toast = [];
    globalThis.window = { t: k => k, ShowcaseAnimations: { playPickFill: (...x) => fill.push(x), playPickRing: (...x) => ring.push(x), killPickStarTweens: (...x) => kill.push(x) } };
    globalThis.document = { querySelector: () => null, querySelectorAll: () => [], body: { classList: { remove() {}, add() {} } } };
    globalThis.Alpine = globalThis.window.Alpine = { raw: x => x };
    globalThis.fetch = (url, opts) => new Promise(resolve => calls.push({ url, body: JSON.parse(opts.body), resolve }));
    _actresses.splice(0, _actresses.length, a); _filteredActresses.splice(0, _filteredActresses.length, a);
    const c = Object.assign({}, stateLightbox(), stateActress(), stateLightboxPicker(), stateLightboxMask(), statePickTier(), {
        currentLightboxActress: a, paginatedActresses: [a], lightboxOpen: true, pills: [], actressPills: [], actressSearch: '',
        $nextTick: fn => fn(), showToast: (...x) => toast.push(x), _resetMask() {}, _refreshActressPhotoLoaded() {},
    });
    t.after(() => { clearTimeout(c.lightboxCloseTimer); for (const [k, d] of saved) { if (d) Object.defineProperty(globalThis, k, d); else delete globalThis[k]; } _actresses.length = 0; _filteredActresses.length = 0; });
    return { c, calls, fill, ring, kill, toast };
}
const ok = () => ({ ok: true, json: async () => ({ success: true }) });
const fail = () => ({ ok: false });

test('[T6-cycle] 四態與繞線', async t => {
    const a = { name: 'A', user_rating: 0 }, { c, calls, ring } = setup(t, a);
    for (const [value, tier] of [[3, 'gold'], [2, 'silver'], [1, 'bronze'], [0, 'none']]) {
        const p = c.toggleActressPickStar(); assert.equal(a.user_rating, value);
        assert.deepEqual(calls.at(-1).body, { name: 'A', tier }); calls.at(-1).resolve(ok()); await p;
    }
    assert.equal(ring.length, 3);
});
test('[T6-inflight] 同人連點鎖', async t => {
    const a = { name: 'A', user_rating: 0 }, { c, calls } = setup(t, a);
    const p = c.toggleActressPickStar(); const p2 = c.toggleActressPickStar();
    try {
        assert.equal(calls.length, 1); assert.equal(a.user_rating, 3);
    } finally {
        calls.forEach(call => call.resolve(ok())); await Promise.all([p, p2]);
    }
});
test('[T6-rollback-same] 同人失敗回滾動畫', async t => {
    const a = { name: 'A', user_rating: 0 }, { c, calls, fill, toast } = setup(t, a);
    const p = c.toggleActressPickStar(); calls[0].resolve(fail()); await p;
    assert.equal(a.user_rating, 0); assert.equal(fill.length, 2); assert.deepEqual(fill[1].slice(2), [true, false]);
    assert.deepEqual(toast[0], ['showcase.pick.save_failed', 'error']);
});
test('[T6-rollback-switched] 換人後不畫回滾', async t => {
    const a = { name: 'A', user_rating: 1 }, { c, calls, fill } = setup(t, a);
    const p = c.toggleActressPickStar(); c.currentLightboxActress = { name: 'B', user_rating: 0 };
    calls[0].resolve(fail()); await p; assert.equal(a.user_rating, 1); assert.equal(fill.length, 1);
});
test('[T6-stale-after-close] 關燈箱與飛行中延遲重篩', async t => {
    const a = { name: 'A', user_rating: 1 }, { c, calls } = setup(t, a);
    c.actressPills = [{ dim: 'pick', value: '1' }]; let count = 0;
    c.applyActressFilterAndSort = () => { count++; };
    const p = c.toggleActressPickStar(); assert.equal(_filteredActresses.length, 1);
    calls[0].resolve(ok()); await p; assert.equal(count, 0); c.closeLightbox(); assert.equal(count, 1);
    c.lightboxOpen = true; a.user_rating = 1; count = 0;
    const p2 = c.toggleActressPickStar(); c.closeLightbox(); assert.equal(count, 0);
    calls[1].resolve(ok()); await p2; assert.equal(count, 1);
    c.lightboxOpen = true; a.user_rating = 1; count = 0;
    const b = { name: 'B', user_rating: 1 }; _actresses.push(b); _filteredActresses.push(b);
    const pa = c.toggleActressPickStar(); c.currentLightboxActress = b;
    const pb = c.toggleActressPickStar(); c.closeLightbox();
    calls[2].resolve(ok()); await pa; assert.equal(count, 0);
    calls[3].resolve(ok()); await pb; assert.equal(count, 1);
});
test('[T6-kill-on-switch] 切人清動畫', t => {
    const { c, kill } = setup(t); c._setActressLightboxIndex(0);
    assert.deepEqual(kill.at(-1), [{ clearTransform: true }]);
});
test('[T6-detached-sync] 跨頁副本與 proxy 單寫', t => {
    const raw = { name: 'A', user_rating: 0 }; let writes = 0;
    const proxy = new Proxy(raw, { set(o, k, v) { writes++; o[k] = v; return true; } });
    const { c } = setup(t, raw); c.paginatedActresses = []; c.currentLightboxActress = proxy; c._matchedActress = { name: 'A' };
    window.Alpine.raw = x => x === proxy ? raw : x;
    c._syncActressesArray('A', { user_rating: 3 });
    assert.equal(raw.user_rating, 3); assert.equal(c._matchedActress.user_rating, 3); assert.equal(writes, 1);
    c._syncActressesArray('A', { photo_url: '/new' }); assert.equal(c._matchedActress.photo_url, '/new'); assert.equal(raw.photo_url, '/new');
});
test('[T6-mask-single-write] 對焦同步女優與影片', async t => {
    const a = { name: 'A', auto_focal: '', crop_mode: 'auto' }, { c, calls } = setup(t, a);
    c.paginatedActresses = []; c.currentLightboxActress = { ...a }; c._matchedActress = { ...a };
    Object.assign(c, { _maskFocalX: 0.25, _maskKind: 'actress', _maskSession: 1, _maskVisible: true, $refs: {} });
    const p = c.confirmMask(); calls[0].resolve({ ok: true, json: async () => ({ success: true, auto_focal: '0.25,0.5' }) }); await p;
    for (const x of [a, c.currentLightboxActress, c._matchedActress]) { assert.equal(x.auto_focal, '0.25,0.5'); assert.equal(x.crop_mode, 'manual'); }
    const video = { path: 'x' }; Object.assign(c, { currentLightboxVideo: video, _maskKind: 'video', _maskVisible: true, _maskSession: 2, _maskFocalX: 0.2, _maskExpectedCoverPath: 'cover' });
    const p2 = c.confirmMask(); calls[1].resolve({ ok: true, json: async () => ({ success: true, auto_focal: '0.2,0.5' }) }); await p2;
    assert.equal(video.auto_focal, '0.2,0.5'); assert.equal(video.crop_mode, 'manual');
});
