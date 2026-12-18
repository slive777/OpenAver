// TASK-224a-T7：分集接續／邊界。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { onEnded } = await import('../vr/vr-playlist.js');

test('T5b-playlist-ended', () => {
    assert.deepEqual(onEnded({ index: 0, count: 2 }), { action: 'next', index: 1 });
    assert.deepEqual(onEnded({ index: 1, count: 2 }), { action: 'stop', summon: true });
    assert.deepEqual(onEnded({ index: 0, count: 1 }), { action: 'stop', summon: true });
});
