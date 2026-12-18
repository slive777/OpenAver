// TASK-224a-T1：目標時間／跳轉量／標題字串格式。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { formatClock, formatSigned, titleOf } = await import('../vr/vr-format.js');

test('T1-format：目標時間／跳轉量／標題字串正確', () => {
    assert.equal(formatClock(2530), '0:42:10');
    assert.equal(formatClock(3909), '1:05:09');
    assert.equal(formatSigned(1820), '+30:20');
    assert.equal(formatSigned(-65), '-1:05');
    assert.equal(formatSigned(3725), '+1:02:05');
    assert.equal(formatSigned(-0.9), '+0:00');
    assert.equal(formatSigned(0.4), '+0:00');

    assert.equal(titleOf({ number: 'SSIS-001', path: '/a/b.mp4' }), 'SSIS-001');
    assert.equal(titleOf({ number: ' ', path: '/a/b\\C-1.mp4' }), 'C-1');
    assert.equal(titleOf({ path: 'x' }), 'x');
    assert.equal(titleOf(undefined), '');
});
