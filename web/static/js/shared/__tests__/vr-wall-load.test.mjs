import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createWallLoader } from '../vr/vr-wall-load.js';

test('bitmap loader resizes large images and flips them', async () => {
    const calls = [];
    const loader = createWallLoader({
        fetchImage: async () => ({ ok: true, blob: async () => ({}) }),
        makeBitmap: async (_blob, options) => {
            calls.push(options);
            return { width: 1600, height: 800, close() {} };
        },
    });
    const result = await loader.load('/cover', { maxW: 800 });
    assert.equal(result.ok, true);
    assert.equal(calls.at(-1).resizeWidth, 800);
    assert.equal(calls.at(-1).imageOrientation, 'flipY');
});

test('small bitmap is not enlarged', async () => {
    const calls = [];
    const loader = createWallLoader({ fetchImage: async () => ({ ok: true, blob: async () => ({}) }), makeBitmap: async (_b, o) => { calls.push(o); return { width: 100, height: 50 }; } });
    assert.equal((await loader.load('/small', { maxW: 800 })).ok, true);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].resizeWidth, undefined);
});

test('non-2xx fetch fails', async () => {
    const loader = createWallLoader({ fetchImage: async () => ({ ok: false }), makeBitmap: async () => { throw new Error('unexpected'); } });
    assert.equal((await loader.load('/bad', { maxW: 800 })).ok, false);
});

test('bitmap arriving after close is released', async () => {
    let resolveBitmap, closed = 0;
    const loader = createWallLoader({ fetchImage: async () => ({ ok: true, blob: async () => ({}) }), makeBitmap: () => new Promise(resolve => { resolveBitmap = resolve; }) });
    const pending = loader.load('/late', { maxW: 800 });
    while (!resolveBitmap) await new Promise(resolve => setImmediate(resolve));
    loader.bump();
    resolveBitmap({ width: 100, close() { closed++; } });
    assert.equal((await pending).ok, false);
    assert.equal(closed, 1);
});
