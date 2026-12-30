import { test } from 'node:test';
import assert from 'node:assert/strict';

globalThis.window = globalThis;
const { sampleGalleryState } = await import('../state-sample-gallery.js');

const makeSg = () => {
    const sg = sampleGalleryState();
    sg.$nextTick = () => {};
    sg.sampleGalleryImages = ['a', 'b', 'c'];
    sg.sampleGalleryIndex = 1;
    return sg;
};
const stripTarget = (W) => ({ closest: (sel) => (sel === '.sg-thumbs' ? { scrollWidth: W, clientWidth: 390 } : null) });
const mainTarget = { closest: () => null };
const touchStart = (sg, target, clientX) => sg._sgTouchStart({ target, touches: [{ clientX }] });
const touchEnd = (sg, clientX) => sg._sgTouchEnd({ changedTouches: [{ clientX }] });

test('drag starting on a scrollable thumb strip does not switch the image', () => {
    const sg = makeSg();
    touchStart(sg, mainTarget, 300);
    touchStart(sg, stripTarget(704), 300);
    touchEnd(sg, 60);
    assert.equal(sg.sampleGalleryIndex, 1);
});

test('swipe still switches the image on the main image and on a strip that fits', () => {
    const sg = makeSg();
    touchStart(sg, mainTarget, 300);
    touchEnd(sg, 60);
    assert.equal(sg.sampleGalleryIndex, 2);
    touchStart(sg, stripTarget(390), 60);
    touchEnd(sg, 300);
    assert.equal(sg.sampleGalleryIndex, 1);
});
