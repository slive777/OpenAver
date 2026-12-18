// TASK-223-T5b：跳轉累加／推住零 seek／稀疏關鍵影格方向。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
    snapToKey, commitTarget, createSeeker, createStickRepeater, classifyStick,
} = await import('../vr/vr-seek.js');

test('T5b-seek-accumulate：連按一次提交、推住零次、稀疏往方向動、sum 回 0 不 seek', () => {
    const keys5 = [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50];
    const dur = 120;

    // 稀疏：from=12 sum=+10 → 與 from 差 ≥1 且方向正確
    const sparse = commitTarget({ from: 12, sum: 10, keys: keys5, duration: dur });
    assert.ok(sparse != null, 'sparse must seek');
    assert.ok((sparse - 12) >= 1, `sparse delta ${sparse - 12}`);
    assert.ok(sparse > 12, `sparse dir ${sparse}`);

    // 近吸附落到起點後方（from=11 want=12→10）：必須方向吸附到 15.01（守 mutation 中段）
    const dirSnap = commitTarget({ from: 11, sum: 1, keys: keys5, duration: dur });
    assert.ok(Math.abs(dirSnap - 15.01) < 1e-6, `dir-snap got ${dirSnap}`);

    // sum 來回抵銷 → 不 seek
    assert.equal(commitTarget({ from: 12, sum: 0, keys: keys5, duration: dur }), null);

    // 連按 +10 ×3，間隔 <400 → 滿 400 ms 才一次
    const s = createSeeker({ settleMs: 400 });
    s.add(10, 0, { current: 5 });
    s.add(10, 100, { current: 5 });
    s.add(10, 200, { current: 5 });
    assert.equal(s.poll(200, { keys: [], duration: dur }), null);
    assert.equal(s.poll(599, { keys: [], duration: dur }), null);
    const once = s.poll(600, { keys: [], duration: dur });
    assert.ok(once && typeof once.target === 'number', 'one commit');
    assert.ok(Math.abs(once.target - 35) < 1e-6, `from+30 got ${once.target}`);
    assert.equal(s.poll(700, { keys: [], duration: dur }), null, 'only once');

    // F1：+10/−10 抵銷後 poll 清狀態；下一輪以新 current 為 from
    const cancel = createSeeker({ settleMs: 400 });
    cancel.add(10, 0, { current: 5 });
    cancel.add(-10, 50, { current: 5 });
    assert.equal(cancel.poll(450, { keys: [], duration: dur }), null, 'sum0 settle → null');
    cancel.add(10, 500, { current: 60 });
    assert.equal(cancel.poll(899, { keys: [], duration: dur }), null);
    const fromNew = cancel.poll(900, { keys: [], duration: dur });
    assert.ok(fromNew && Math.abs(fromNew.target - 70) < 1e-6, `new from got ${JSON.stringify(fromNew)}`);

    // 推住 2 秒：每 16 ms touch+step，poll 全程 null；放手後 +400 恰一次
    const hold = createSeeker({ settleMs: 400 });
    const rep = createStickRepeater({ firstMs: 600, repeatMs: 250 });
    let fires = 0;
    for (let now = 0; now <= 2000; now += 16) {
        const d = rep.step(1, now);
        if (d) {
            fires += 1;
            hold.add(d * 10, now, { current: 12 });
        }
        hold.touch(now);
        assert.equal(hold.poll(now, { keys: keys5, duration: dur }), null, `hold poll@${now}`);
    }
    assert.ok(fires >= 2, `repeater must fire across 600ms gap, got ${fires}`);
    // 若沒 touch，首次 600>400 會在 ~400 就提交；此處放手後才提交
    rep.step(0, 2000);
    assert.equal(hold.poll(2399, { keys: keys5, duration: dur }), null);
    const after = hold.poll(2400, { keys: keys5, duration: dur });
    assert.ok(after && after.target > 12, `release commit ${JSON.stringify(after)}`);
    assert.equal(hold.poll(2500, { keys: keys5, duration: dur }), null);

    // classifyStick：|x|>=0.7 左右優先；否則 |y|>=0.4 上下
    assert.deepEqual(classifyStick(0.8, 0.5), { x: 1, y: 0 });
    assert.equal(classifyStick(0.2, -0.5).y < 0, true);
    const mid = classifyStick(0.6, 0.5);
    assert.equal(mid.x, 0, '0.6 not left/right');
    assert.ok(mid.y !== 0 && Math.abs(mid.y - 0.5) < 1e-9, `y continuous got ${mid.y}`);
    assert.equal(snapToKey([], 3, 0, 10) >= 0, true);
});
