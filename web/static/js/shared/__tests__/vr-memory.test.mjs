import test from 'node:test';
import assert from 'node:assert/strict';
import { videoMemoryKey, readMemory, writeMemory } from '../vr/vr-memory.js';

test('T7-memory', () => {
    assert.equal(videoMemoryKey('/a'), videoMemoryKey('/a')); assert.notEqual(videoMemoryKey('/a'), videoMemoryKey('/b'));
    const data = new Map(), storage = { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) };
    const parts = [{ url: '/api/gallery/video?path=%2Fa' }, { url: '/api/gallery/video?path=%2Fb' }];
    writeMemory(storage, videoMemoryKey('/a', parts), { swap: true });
    assert.equal(readMemory(storage, videoMemoryKey('/b', parts)).swap, true);
    const broken = { getItem() { throw Error('unavailable'); }, setItem() { throw Error('unavailable'); } };
    assert.deepEqual(readMemory(broken, 'key'), {}); assert.doesNotThrow(() => writeMemory(broken, 'key', {}));
    assert.deepEqual(readMemory(null, 'key'), {}); assert.doesNotThrow(() => writeMemory(null, 'key', {}));
});
