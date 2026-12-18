// TASK-224a-T3：剛才位置／活動手把／按住退出（純邏輯，假時鐘與假向量注入）。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const { createJumpMark } = await import('../vr/vr-jump-mark.js');
const { createActivity } = await import('../vr/vr-activity.js');
const { createHold } = await import('../vr/vr-hold.js');

/** 繞 Y 軸轉 deg 度的單位向量（基準 {0,0,1}）。 */
function yaw(deg) {
    const r = (deg * Math.PI) / 180;
    return { x: Math.sin(r), y: 0, z: Math.cos(r) };
}

test('T3-jump-mark：大跳留記號、小跳不蓋、連點來回、clear 消失', () => {
    const jm = createJumpMark();
    assert.equal(jm.get(), null);
    assert.equal(jm.commitScrub(40, 100), true);
    assert.equal(jm.get(), 40);
    assert.equal(jm.commitScrub(100, 110), false);
    assert.equal(jm.get(), 40);
    assert.equal(jm.jumpBack(95), 40);
    assert.equal(jm.get(), 95);
    assert.equal(jm.jumpBack(40), 95);
    assert.equal(jm.get(), 40);
    jm.clear();
    assert.equal(jm.get(), null);
    assert.equal(jm.jumpBack(10), null);
});

test('T3-activity：轉過門檻才算動、靜止維持最後者、從沒動過永不 current', () => {
    const act = createActivity();
    const still = yaw(0);
    const nudge = yaw(0.3);
    const swing = yaw(2);
    act.update('A', still);
    act.update('B', still);
    assert.equal(act.current(), null);
    act.update('A', swing);
    act.update('B', still);
    assert.equal(act.current(), 'A');
    act.update('A', swing);
    act.update('B', nudge);
    assert.equal(act.current(), 'A');
    act.update('B', swing);
    assert.equal(act.current(), 'B');
    act.update('A', swing);
    act.update('B', swing);
    assert.equal(act.current(), 'B');
    act.forget('B');
    assert.equal(act.current(), null);
    act.update('C', still);
    assert.equal(act.current(), null);
    act.update('C', still, true);
    assert.equal(act.current(), 'C');
});

test('T3-hold：單點不 fired、滿 1s 恰一次、重按重算、hint 停留 1.5s', () => {
    const h = createHold();
    assert.deepEqual(h.step(false, 0), { fired: false, progress: 0, hint: false });
    assert.equal(h.step(true, 0).fired, false);
    assert.equal(h.step(true, 500).fired, false);
    assert.ok(h.step(true, 500).progress < 1);
    assert.equal(h.step(false, 500).fired, false);
    assert.equal(h.step(false, 500).hint, true);
    const full = h.step(true, 1000);
    assert.equal(full.fired, false);
    assert.equal(h.step(true, 2000).fired, true);
    assert.equal(h.step(true, 2000).progress, 1);
    assert.equal(h.step(true, 2500).fired, false);
    assert.equal(h.step(false, 2500).hint, true);
    assert.equal(h.step(false, 3999).hint, true);
    assert.equal(h.step(false, 4000).hint, false);
    h.reset();
    assert.deepEqual(h.step(false, 5000), { fired: false, progress: 0, hint: false });
});
