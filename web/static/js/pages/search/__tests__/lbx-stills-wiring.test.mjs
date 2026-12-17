import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
globalThis.window = globalThis;
globalThis.document = { activeElement: { tagName: 'DIV' } };
const { searchStateNavigation } = await import('../state/navigation.js');
const { searchStateGridMode } = await import('../state/grid-mode.js');
const { searchStateWishlist } = await import('../state/wishlist.js');
const { lbxStillsState } = await import('../../../shared/state-lbx-stills.js');
function component(owner) {
    const calls = { close: 0, video: 0, next: 0, exit: 0 };
    const c = Object.assign({}, searchStateNavigation(), searchStateGridMode(), searchStateWishlist(),
        lbxStillsState({ rail: strip => strip.querySelector('.lbx-stills-rail') }), {
            lightboxOpen: owner === 'search', wishlistLightboxOpen: owner === 'wishlist', sampleGalleryOpen: false,
            lbxStillsActive: () => true, lbxStillsExit: () => calls.exit++, lbxStillsNext: () => calls.next++,
            closeLightbox: () => calls.close++, closeWishlistLightbox: () => calls.close++,
            nextLightboxVideo: () => calls.video++, prevLightboxVideo: () => calls.video++,
            nextWishlistLightbox: () => calls.video++, prevWishlistLightbox: () => calls.video++,
        });
    return { c, calls };
}
test('esc exits stills before closing the lightbox', () => {
    for (const owner of ['search', 'wishlist']) {
        const { c, calls } = component(owner);
        c.handleKeydown({ key: 'Escape', preventDefault() {} });
        assert.equal(calls.close, 0, owner);
        assert.equal(calls.exit, 1, owner);
    }
});
test('touch end while stills is open never changes the video', () => {
    for (const owner of ['search', 'wishlist']) {
        const { c, calls } = component(owner);
        const target = { closest: selector => selector === '.lbx-stills-stage' ? {} : null };
        const start = { target, touches: [{ clientX: 200, clientY: 10 }] };
        const end = { target, changedTouches: [{ clientX: 20, clientY: 10 }] };
        if (owner === 'search') { c._lbTouchStart(start); c._lbTouchEnd(end); }
        else { c._wishlistLbTouchStart(start); c._wishlistLbTouchEnd(end); }
        assert.equal(calls.video, 0, owner);
        assert.equal(calls.next, 1, owner);
    }
});
test('wheel while stills is open never changes the video', () => {
    for (const owner of ['search', 'wishlist']) {
        const { c, calls } = component(owner);
        const rail = { scrollLeft: 0 }, strip = { querySelector: () => rail };
        const event = inside => ({ deltaX: 100, deltaY: 0, target: { closest: s => inside && s === '.lbx-stills-strip' ? strip : null }, preventDefault() {} });
        c.handleWheel(event(false));
        assert.equal(calls.video, 0, owner);
        assert.equal(calls.next, 1, owner);
        c.handleWheel(event(true));
        assert.equal(rail.scrollLeft, 100, owner);
        assert.equal(calls.next, 1, owner);
    }
});
