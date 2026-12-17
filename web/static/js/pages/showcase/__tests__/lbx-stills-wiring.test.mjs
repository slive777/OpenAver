import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const { stateLightbox } = await import('../state-lightbox.js');
const { lbxStillsState } = await import('../../../shared/state-lbx-stills.js');
globalThis.window = globalThis;
function component() {
    const calls = { close: 0, video: 0, next: 0, exit: 0 };
    const c = Object.assign({}, stateLightbox(), lbxStillsState({ rail: strip => strip.querySelector() }), {
        lightboxOpen: true, currentLightboxActress: null, lbxStillsActive: () => true,
        lbxStillsExit: () => calls.exit++, lbxStillsNext: () => calls.next++,
        closeLightbox: () => calls.close++, nextLightboxVideo: () => calls.video++, prevLightboxVideo: () => calls.video++,
    });
    return { c, calls };
}
test('esc exits stills before closing the lightbox', () => {
    const { c, calls } = component();
    c.handleKeydown({ key: 'Escape', target: { tagName: 'DIV' }, preventDefault() {}, stopPropagation() {} });
    assert.equal(calls.close, 0);
    assert.equal(calls.exit, 1);
});
test('touch end while stills is open never changes the video', () => {
    const { c, calls } = component();
    const target = { closest: selector => selector === '.lbx-stills-stage' ? {} : null };
    c._lbTouchStart({ target, touches: [{ clientX: 200, clientY: 10 }] });
    c._lbTouchEnd({ target, changedTouches: [{ clientX: 20, clientY: 10 }] });
    assert.equal(calls.video, 0);
    assert.equal(calls.next, 1);
});
test('wheel while stills is open never changes the video', () => {
    const { c, calls } = component();
    const rail = { scrollLeft: 0 };
    const strip = { querySelector: () => rail };
    const event = (inside, dx, dy) => ({ deltaX: dx, deltaY: dy, target: { closest: s => inside && s === '.lbx-stills-strip' ? strip : null }, preventDefault() {} });
    c.handleWheel(event(false, 100, 0));
    assert.equal(calls.video, 0);
    assert.equal(calls.next, 1);
    c.handleWheel(event(false, 0, 100));
    assert.equal(calls.video, 0);
    assert.equal(calls.next, 2);
    c.handleWheel(event(true, 0, 100));
    c.handleWheel(event(true, 50, 0));
    assert.equal(rail.scrollLeft, 150);
    assert.equal(calls.next, 2);
});
