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

const tick = () => new Promise(resolve => setImmediate(resolve));

test('bitmap creation is serialized while downloads run in parallel, even after rejection', async () => {
    let active = 0, peak = 0, fetched = 0;
    const releases = [];
    const loader = createWallLoader({
        fetchImage: async url => { fetched++; return { ok: true, blob: async () => url }; },
        makeBitmap: blob => new Promise((resolve, reject) => {
            active++; peak = Math.max(peak, active);
            releases.push(() => { active--; if (blob === '1') reject(new Error('decode')); else resolve({ width: 1 }); });
        }),
        setTimer: () => ({}), clearTimer: () => {},
    });
    const pending = ['1', '2', '3'].map(url => loader.load(url));
    await tick();
    assert.equal(fetched, 3);
    assert.equal(peak, 1);
    for (let i = 0; i < 3; i++) { releases[i](); await tick(); }
    assert.deepEqual((await Promise.all(pending)).map(r => r.ok), [false, true, true]);
    assert.equal(peak, 1);
});

test('bump prevents queued bitmap creation', async () => {
    let release, calls = 0;
    const loader = createWallLoader({
        fetchImage: async () => ({ ok: true, blob: async () => ({}) }),
        makeBitmap: () => { calls++; return new Promise(resolve => { release = resolve; }); },
        setTimer: () => ({}), clearTimer: () => {},
    });
    const pending = [loader.load('1'), loader.load('2'), loader.load('3')];
    await tick();
    loader.bump();
    release({ width: 1, close() {} });
    await tick();
    assert.equal(calls, 1);
    assert.deepEqual((await Promise.all(pending)).map(r => r.ok), [false, false, false]);
});

test('injected timer handles are cleared on completion', async () => {
    const handle = {}, cleared = [];
    const loader = createWallLoader({ loadImage: async () => ({}), setTimer: () => handle, clearTimer: timer => cleared.push(timer) });
    assert.equal((await loader.load('1')).ok, true);
    assert.deepEqual(cleared, [handle]);
});
