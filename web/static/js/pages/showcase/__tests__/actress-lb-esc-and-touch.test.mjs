import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const savedStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
let stateLightbox;
try {
    globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
    ({ stateLightbox } = await import('../state-lightbox.js'));
} finally {
    if (savedStorage) Object.defineProperty(globalThis, 'localStorage', savedStorage);
    else delete globalThis.localStorage;
}
const { stateLightboxPicker } = await import('../state-lightbox-picker.js');
const { stateLightboxMask } = await import('../state-lightbox-mask.js');
const { stateActress } = await import('../state-actress.js');
const { stateLightboxAp } = await import('../state-lightbox-ap.js');
const wheel = await import('../../../shared/lbx-wheel.js');

function withGlobals(fn) {
    const saved = new Map(['window', 'document', 'getComputedStyle'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
    const meta = { scrollTop: 42 };
    try {
        globalThis.window = globalThis;
        globalThis.document = { querySelector: selector => selector === '.showcase-lightbox .lbx-ap-meta' ? meta : null };
        globalThis.getComputedStyle = () => ({});
        fn(meta);
    } finally {
        for (const [key, descriptor] of saved) {
            if (descriptor) Object.defineProperty(globalThis, key, descriptor);
            else delete globalThis[key];
        }
    }
}
function component(overrides = {}) {
    const counts = { close: 0, next: 0, prev: 0 };
    const c = Object.assign({}, stateLightbox(), stateLightboxPicker(), stateLightboxMask(), stateActress(), stateLightboxAp(), {
        lightboxOpen: true, showFavoriteActresses: true, currentLightboxActress: { name: 'A' },
        similarModeOpen: false, similarModeMobileOpen: false, removeActressModalOpen: false,
        _pickerOpen: false, rescrapeOpen: false, deleteVideoModalOpen: false, sampleGalleryOpen: false,
        _pillEditor: null, _releaseEditor: null, _maskVisible: false, $refs: {},
        $nextTick: fn => fn(), closeLightbox: () => counts.close++,
        nextActressLightbox: () => counts.next++, prevActressLightbox: () => counts.prev++,
    }, overrides);
    return { c, counts };
}
function esc(c) {
    c.handleKeydown({ key: 'Escape', target: { tagName: 'DIV' }, preventDefault() {}, stopPropagation() {} });
}
function el(classes = [], parent = null, metrics = {}) {
    return { ...metrics, closest(selector) { return classes.includes(selector.slice(1)) ? this : parent?.closest(selector) ?? null; } };
}

test('[T5-esc-layers] 封面、標籤、燈箱逐層退回', () => withGlobals(meta => {
    const { c, counts } = component({ lbxApCover: { number: 'A' }, _actressChipsExpanded: { aliases: true, info: true } });
    esc(c);
    assert.equal(c.lbxApCover, null);
    assert.equal(c._actressChipsIsExpanded(), true);
    assert.equal(counts.close, 0);
    esc(c);
    assert.equal(c._actressChipsIsExpanded(), false);
    assert.equal(meta.scrollTop, 0);
    assert.equal(counts.close, 0);
    esc(c);
    assert.equal(counts.close, 1);
}));

test('[T5-esc-hero-chips] Hero 收標籤，影片直接關閉', () => withGlobals(() => {
    const hero = component({ showFavoriteActresses: false, _actressChipsExpanded: { aliases: true, info: true } });
    esc(hero.c);
    assert.equal(hero.c._actressChipsIsExpanded(), false);
    assert.equal(hero.counts.close, 0);
    esc(hero.c);
    assert.equal(hero.counts.close, 1);
    const video = component({ showFavoriteActresses: false, currentLightboxActress: null, _actressChipsExpanded: { aliases: true, info: true } });
    esc(video.c);
    assert.equal(video.counts.close, 1);
}));

test('[T5-prev-hero-reset] 返回 Hero 重設標籤與來源', () => withGlobals(() => {
    const { c, counts } = component({ showFavoriteActresses: false, currentLightboxActress: null, lightboxIndex: 0,
        _isPreciseActressMatch: true, _matchedActress: { name: 'A', is_favorite: true },
        _actressChipsExpanded: { aliases: true, info: true }, actressLightboxSource: 'wall',
        _resetMask() {}, _refreshActressPhotoLoaded() {}, _lightboxGeneration: 0 });
    c.prevLightboxVideo();
    c._lightboxGeneration++; // invalidate deferred animation before globals are restored
    assert.deepEqual(c._actressChipsExpanded, { aliases: false, info: false });
    assert.equal(c.actressLightboxSource, 'hero');
    esc(c);
    assert.equal(counts.close, 1);
}));

test('[T5-wheel-yield-h] 僅溢出的片單交還橫向滾輪', () => withGlobals(() => {
    assert.equal(typeof wheel.shouldYieldHorizontalWheel, 'function');
    const overflowing = el(['lbx-ap-strip'], null, { scrollWidth: 500, clientWidth: 300 });
    const fitting = el(['lbx-ap-strip'], null, { scrollWidth: 300, clientWidth: 300 });
    assert.equal(wheel.shouldYieldHorizontalWheel(el([], overflowing)), true);
    assert.equal(wheel.shouldYieldHorizontalWheel(el([], fitting)), false);
    assert.equal(wheel.shouldYieldHorizontalWheel(el()), false);
}));

test('[T5-touch-strip] 溢出片單觸控不切換女優', () => withGlobals(() => {
    const { c, counts } = component();
    const overflowing = el(['lbx-ap-strip'], null, { scrollWidth: 500, clientWidth: 300 });
    const fitting = el(['lbx-ap-strip'], null, { scrollWidth: 300, clientWidth: 300 });
    const swipe = target => {
        c._lbTouchStart({ target, touches: [{ clientX: 300, clientY: 400 }] });
        c._lbTouchEnd({ changedTouches: [{ clientX: 100, clientY: 405 }] });
    };
    c._lbTouchStartX = 123; c._lbTouchStartY = 456;
    swipe(el([], overflowing));
    assert.equal(counts.next, 0); assert.equal(counts.prev, 0);
    assert.equal(c._lbTouchStartX, null); assert.equal(c._lbTouchStartY, null);
    swipe(el());
    assert.equal(counts.next, 1);
    swipe(el([], fitting));
    assert.equal(counts.next, 2); assert.equal(counts.prev, 0);
}));
