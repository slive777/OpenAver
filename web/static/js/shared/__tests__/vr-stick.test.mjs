// TASK-224a-T1：搖桿方向鎖（INV-S1）——右推手滑斜角不解鎖垂直。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { createStickLock, STICK_STEP, STICK_VERT, STICK_CENTER } = await import('../vr/vr-stick.js');

test('T1-axis-lock：右推手滑斜角不解鎖；回中才解鎖；先上後右輸出 x=0', () => {
    assert.equal(STICK_STEP, 0.7);
    assert.equal(STICK_VERT, 0.4);
    assert.equal(STICK_CENTER, 0.3);

    const lock = createStickLock();

    // 右推 → 鎖水平
    assert.deepEqual(lock.read(0.8, 0), { x: 1, y: 0 });
    // 斜到上：仍鎖水平、x<step → {x:0,y:0}（不會放大）
    assert.deepEqual(lock.read(0.5, 0.9), { x: 0, y: 0 });
    // x 降到 0.5（≥center）期間 y 再大仍輸出 0，且不解鎖
    assert.deepEqual(lock.read(0.5, 0.2), { x: 0, y: 0 });
    assert.deepEqual(lock.read(0, 0.9), { x: 0, y: 0 }, '未回中心前垂直軸恆 0');
    // 回中心 → 解鎖
    assert.deepEqual(lock.read(0, 0), { x: 0, y: 0 });
    // 上推 → 鎖垂直
    assert.deepEqual(lock.read(0, 0.9), { x: 0, y: 0.9 });

    // 先上推（鎖垂直）後 x=0.8：輸出 x=0
    const v = createStickLock();
    assert.deepEqual(v.read(0, 0.9), { x: 0, y: 0.9 });
    assert.deepEqual(v.read(0.8, 0.9), { x: 0, y: 0.9 });
    assert.equal(v.read(0.8, 0.9).x, 0);

    // reset 解除鎖定
    v.reset();
    assert.deepEqual(v.read(0.8, 0), { x: 1, y: 0 });
});
