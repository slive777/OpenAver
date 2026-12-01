import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
let stateLightbox;
try {
    globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
    ({ stateLightbox } = await import('../state-lightbox.js'));
} finally {
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage);
    else delete globalThis.localStorage;
}
const { _filteredVideos, _filteredActresses } = await import('../state-base.js');

function withScene(fn) {
    const saved = new Map(['window', 'document', 'gsap', 'CSS'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
    const videos = _filteredVideos.slice(), actresses = _filteredActresses.slice();
    const rect = { width: 100, height: 150 };
    const img = { src: 'lightbox.jpg', getBoundingClientRect: () => rect };
    const hero = {}, video = {}, actress = {}, calls = [];
    const root = { style: { removeProperty() {} }, classList: { add() {}, remove() {} },
        querySelector: selector => selector === '.lightbox-cover img' ? img : null,
        addEventListener() {}, removeEventListener() {} };
    let c;
    try {
        globalThis.window = { GhostFly: { playLightboxToGrid: (...args) => calls.push(args) }, ShowcaseAnimations: {} };
        globalThis.document = { body: { classList: { add() {}, remove() {} } }, querySelector(selector) {
            if (selector === '.showcase-lightbox:not(.wishlist-lightbox)') return root;
            if (selector === '.showcase-grid .hero-card') return hero;
            if (selector === '[data-flip-id="video-path"]') return video;
            if (selector === '[data-flip-id="actress:A"]') return actress;
            return null;
        } };
        globalThis.CSS = { escape: value => value };
        _filteredVideos.splice(0, _filteredVideos.length, { path: 'video-path' });
        _filteredActresses.splice(0, _filteredActresses.length, { name: 'A' });
        c = Object.assign(stateLightbox(), {
            lightboxOpen: true, showFavoriteActresses: false, currentLightboxActress: { name: 'A' },
            _matchedActress: { name: 'A', is_favorite: true }, _isPreciseActressMatch: true,
            $nextTick: callback => callback(), _navBlockedByFocalEdit: () => false, _resetMask() {}, _refreshActressPhotoLoaded() {},
            _fetchLiveAliases() {}, _pickHasInFlight: () => false, _pickFilterStale: () => false,
            _actressPickHasInFlight: () => false,
        });
        fn({ c, calls, rect, img, hero, video, actress });
    } finally {
        if (c) { clearTimeout(c.lightboxCloseTimer); c._lightboxGeneration++; }
        _filteredVideos.splice(0, _filteredVideos.length, ...videos);
        _filteredActresses.splice(0, _filteredActresses.length, ...actresses);
        for (const [key, descriptor] of saved) {
            if (descriptor) Object.defineProperty(globalThis, key, descriptor);
            else delete globalThis[key];
        }
    }
}

test('[T6-hero-reenter] 展開標籤後重入不重設燈箱', () => withScene(({ c }) => {
    const expanded = { aliases: true, info: true };
    c._actressChipsExpanded = expanded;
    const generation = c._lightboxGeneration;
    c.openHeroCardLightbox();
    assert.equal(c._actressChipsExpanded, expanded);
    assert.equal(c._lightboxGeneration, generation);
}));

test('[T6-hero-close-fly] 影片退回 Hero 後關閉飛回卡片', () => withScene(({ c, calls, rect, img, hero }) => {
    c.lightboxIndex = 0;
    c.currentLightboxActress = null;
    c.prevLightboxVideo();
    c._lightboxGeneration++;
    c.closeLightbox();
    assert.equal(calls.length, 1);
    assert.equal(calls[0][0], rect);
    assert.equal(calls[0][1], hero);
    assert.equal(calls[0][2].coverSrc, img.src);
    assert.equal(calls[0][2].fromImg, img);
}));

test('[T6-close-dispatch] 關閉影片、女優牆與相似影片時各自分流', () => withScene(({ c, calls, video, actress }) => {
    c.lightboxIndex = 0;
    c.currentLightboxActress = null;
    c.closeLightbox();
    assert.equal(calls.length, 1);
    assert.equal(calls[0][1], video);
    c.lightboxOpen = true;
    c.showFavoriteActresses = true;
    c.lightboxIndex = -1;
    c.actressLightboxIndex = 0;
    c.currentLightboxActress = { name: 'A' };
    c.closeLightbox();
    assert.equal(calls.length, 2);
    assert.equal(calls[1][1], actress);
    // 女優在燈箱開啟期間被篩掉，關閉時不能飛向 Hero。
    c.lightboxOpen = true;
    c.actressLightboxIndex = 5;
    c.closeLightbox();
    assert.equal(calls.length, 2);
    c.lightboxOpen = true;
    c.showFavoriteActresses = false;
    c.similarExitVideo = { path: 'similar' };
    c.closeLightbox();
    assert.equal(calls.length, 2);
}));
