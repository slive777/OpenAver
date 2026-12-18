// TASK-223-T5b：detectProjection 五個 oracle。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { detectProjection } = await import('../vr/vr-projection.js');

test('T5b-projection：五個 oracle 與非有限高', () => {
    for (const [w, h, exp] of [
        [8192, 4096, '180'],
        [3840, 2160, 'flat'],
        [2048, 1024, 'flat'],
        [4096, 2100, '180'],
        [4096, 1800, 'flat'],
        [4096, 0, 'flat'],
        [4096, NaN, 'flat'],
    ]) {
        assert.equal(detectProjection(w, h), exp, `${w}x${h}`);
    }
});
