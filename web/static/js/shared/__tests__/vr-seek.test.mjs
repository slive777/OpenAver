// TASK-223-T5b／TASK-224b-T2：跳轉累加／推住零 seek／STICK_REARM／兩段合併窗。
import { test } from 'node:test';
import assert from 'node:assert/strict';

const {
    snapToKey, commitTarget, createSeeker, createStickRepeater,
    TAP_SETTLE_MS, HELD_SETTLE_MS, HOLD_AS_PUSH_MS, STICK_REARM,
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

    // 連按 +10 ×3，間隔 <TAP → 滿 TAP_SETTLE_MS 才一次
    const s = createSeeker();
    s.add(10, 0, { current: 5 });
    s.add(10, 100, { current: 5 });
    s.add(10, 200, { current: 5 });
    assert.equal(s.poll(200, { keys: [], duration: dur }), null);
    assert.equal(s.poll(200 + TAP_SETTLE_MS - 1, { keys: [], duration: dur }), null);
    const once = s.poll(200 + TAP_SETTLE_MS, { keys: [], duration: dur });
    assert.ok(once && typeof once.target === 'number', 'one commit');
    assert.ok(Math.abs(once.target - 35) < 1e-6, `from+30 got ${once.target}`);
    assert.equal(s.poll(200 + TAP_SETTLE_MS + 100, { keys: [], duration: dur }), null, 'only once');

    // F1：+10/−10 抵銷後 poll 清狀態；下一輪以新 current 為 from
    const cancel = createSeeker();
    cancel.add(10, 0, { current: 5 });
    cancel.add(-10, 50, { current: 5 });
    assert.equal(cancel.poll(50 + TAP_SETTLE_MS, { keys: [], duration: dur }), null, 'sum0 settle → null');
    cancel.add(10, 500, { current: 60 });
    assert.equal(cancel.poll(500 + TAP_SETTLE_MS - 1, { keys: [], duration: dur }), null);
    const fromNew = cancel.poll(500 + TAP_SETTLE_MS, { keys: [], duration: dur });
    assert.ok(fromNew && Math.abs(fromNew.target - 70) < 1e-6, `new from got ${JSON.stringify(fromNew)}`);

    // 推住 2 秒：setPushing 擋提交；放手後 HELD_SETTLE_MS 恰一次（本段 ≥ HOLD_AS_PUSH_MS）
    const hold = createSeeker();
    const rep = createStickRepeater({ firstMs: 600, repeatMs: 250 });
    let fires = 0;
    for (let now = 0; now <= 2000; now += 16) {
        const d = rep.step(1, 1, now);
        if (d) {
            fires += 1;
            hold.add(d * 10, now, { current: 12 });
        }
        hold.setPushing(true, true, now);
        assert.equal(hold.poll(now, { keys: keys5, duration: dur }), null, `hold poll@${now}`);
    }
    assert.ok(fires >= 2, `repeater must fire across 600ms gap, got ${fires}`);
    assert.ok(2000 >= HOLD_AS_PUSH_MS, 'fixture holds long enough');
    hold.setPushing(false, false, 2000);
    rep.step(0, 0, 2000);
    assert.equal(hold.poll(2000 + HELD_SETTLE_MS - 1, { keys: keys5, duration: dur }), null);
    const after = hold.poll(2000 + HELD_SETTLE_MS, { keys: keys5, duration: dur });
    assert.ok(after && after.target > 12, `release commit ${JSON.stringify(after)}`);
    assert.equal(hold.poll(2000 + HELD_SETTLE_MS + 100, { keys: keys5, duration: dur }), null);

    assert.equal(snapToKey([], 3, 0, 10) >= 0, true);
    assert.ok(STICK_REARM < 0.7, 'rearm below step');
});

test('T2-F1 推住中不提交：掉格、門檻抖動、兩手同推 poll 皆 null', async () => {
    const { createInput } = await import('../vr/vr-input.js');
    const keys = [];
    const dur = 200;

    // 單元：pushing 期間即使 now 大跳也不提交
    const s = createSeeker();
    s.add(10, 0, { current: 5 });
    s.setPushing(true, true, 0);
    assert.equal(s.poll(0, { keys, duration: dur }), null);
    assert.equal(s.poll(5000, { keys, duration: dur }), null, '掉格後仍推著不提交');
    s.setPushing(false, false, 5000);
    assert.equal(s.poll(5000 + HELD_SETTLE_MS - 1, { keys, duration: dur }), null);
    assert.ok(s.poll(5000 + HELD_SETTLE_MS, { keys, duration: dur }), '長推放開後提交');

    // 門檻抖動 0.69／0.71：全程不提交
    function makePad(axes = [0, 0, 0, 0]) {
        return { axes: axes.slice(), buttons: Array.from({ length: 6 }, () => ({ pressed: false })) };
    }
    const calls = { seek: [] };
    const input = createInput({
        getCurrent: () => 5, getDuration: () => dur, getKeys: () => keys,
        seekTo: t => calls.seek.push(t), toggleTray: () => {}, exit: () => {},
    });
    const right = makePad(), left = makePad();
    const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
    for (let now = 0; now <= 1000; now += 16) {
        right.axes[2] = (Math.floor(now / 16) % 2 === 0) ? 0.71 : 0.69;
        right.axes[3] = 0;
        input.tick({ pads, now });
        assert.equal(calls.seek.length, 0, `jitter seek@${now}`);
    }

    // 兩手同推：任一手在推就不提交
    const calls2 = { seek: [] };
    const input2 = createInput({
        getCurrent: () => 5, getDuration: () => dur, getKeys: () => keys,
        seekTo: t => calls2.seek.push(t), toggleTray: () => {}, exit: () => {},
    });
    const r2 = makePad([0, 0, 1, 0]), l2 = makePad([0, 0, 1, 0]);
    const pads2 = [{ pad: l2, hand: 'left' }, { pad: r2, hand: 'right' }];
    for (let now = 0; now <= 400; now += 16) input2.tick({ pads: pads2, now });
    assert.equal(calls2.seek.length, 0, '兩手同推不提交');
    l2.axes[2] = 0;
    for (let now = 416; now <= 800; now += 16) input2.tick({ pads: pads2, now });
    assert.equal(calls2.seek.length, 0, '剩右手仍推不提交');
});

test('T2-F2 放開等待與抖動：長推 80ms、輕推／skip 250、抖動累加同、0.55 兩下、三推 +30', async () => {
    const { createInput } = await import('../vr/vr-input.js');
    const dur = 200;

    function makePad(axes = [0, 0, 0, 0]) {
        return { axes: axes.slice(), buttons: Array.from({ length: 6 }, () => ({ pressed: false })) };
    }
    function fixture() {
        const calls = { seek: [] };
        const input = createInput({
            getCurrent: () => 5, getDuration: () => dur, getKeys: () => [],
            seekTo: t => calls.seek.push(t), toggleTray: () => {}, exit: () => {},
        });
        return { input, calls };
    }

    // 長推 ≥300ms 放開：79ms 仍 0、80ms 恰 1；repeater 放開前一刻剛 repeat 過也一樣
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        for (let now = 0; now <= 900; now += 16) input.tick({ pads, now });
        assert.ok(calls.seek.length === 0, '推住中 0');
        // 放開前一格仍可能 repeat（900 已過 first+repeats）；再放開
        right.axes[2] = 0;
        input.tick({ pads, now: 916 });
        const releaseAt = 916;
        input.tick({ pads, now: releaseAt + HELD_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0, '放開後 79ms 仍 0');
        input.tick({ pads, now: releaseAt + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 1, '放開後 80ms 恰 1');
    }

    // 輕推／skip → 250ms
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        input.tick({ pads, now: 0 });
        right.axes[2] = 0;
        input.tick({ pads, now: 16 });
        input.tick({ pads, now: 16 + TAP_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0);
        input.tick({ pads, now: 16 + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1);

        const { input: input2, calls: c2 } = fixture();
        input2.skip(10, 0);
        input2.tick({ pads: [null, null], now: TAP_SETTLE_MS - 1 });
        assert.equal(c2.seek.length, 0);
        input2.tick({ pads: [null, null], now: TAP_SETTLE_MS });
        assert.equal(c2.seek.length, 1);
    }

    // 0.69／0.71 抖動 1 秒：累加量與一直推住 1 秒相同
    {
        const jitter = fixture();
        const solid = fixture();
        const jr = makePad(), jl = makePad();
        const sr = makePad(), sl = makePad();
        const jp = [{ pad: jl, hand: 'left' }, { pad: jr, hand: 'right' }];
        const sp = [{ pad: sl, hand: 'left' }, { pad: sr, hand: 'right' }];
        for (let now = 0; now <= 1000; now += 16) {
            jr.axes[2] = (Math.floor(now / 16) % 2 === 0) ? 0.71 : 0.69;
            jr.axes[3] = 0;
            sr.axes[2] = 1; sr.axes[3] = 0;
            jitter.input.tick({ pads: jp, now });
            solid.input.tick({ pads: sp, now });
        }
        assert.equal(jitter.calls.seek.length, 0);
        assert.equal(solid.calls.seek.length, 0);
        assert.equal(
            jitter.input.hudState().seekDelta,
            solid.input.hudState().seekDelta,
            '抖動累加量須與一直推住相同',
        );
    }

    // 靜止值 0.55 短推兩下（間隔 ≥80ms）→ +20
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        // 第一下
        right.axes[2] = 1; right.axes[3] = 0;
        input.tick({ pads, now: 0 });
        right.axes[2] = 0.55; // ≥REARM、<STEP，停在靜止值
        for (let now = 16; now <= 16 + HELD_SETTLE_MS; now += 16) input.tick({ pads, now });
        // 第二下（間隔已 ≥80）
        right.axes[2] = 1;
        input.tick({ pads, now: 200 });
        right.axes[2] = 0.55;
        for (let now = 216; now <= 216 + HELD_SETTLE_MS; now += 16) input.tick({ pads, now });
        right.axes[2] = 0;
        const releaseAt = 216 + HELD_SETTLE_MS + 16;
        input.tick({ pads, now: releaseAt });
        input.tick({ pads, now: releaseAt + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1);
        assert.equal(input.hudState().seekDelta, 0);
        // 兩次首次按下 = +20；目標 from 5 + 20
        assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 20, keys: [], duration: dur }));
    }

    // 快速三推、中間各回中心 50ms → +30 一次
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        let t = 0;
        for (let i = 0; i < 3; i++) {
            right.axes[2] = 1; right.axes[3] = 0;
            input.tick({ pads, now: t });
            t += 16;
            right.axes[2] = 0; // < STICK_REARM → 立即解除 held
            input.tick({ pads, now: t });
            t += 50;
        }
        assert.equal(input.hudState().seekDelta, 30, '三推累加 +30');
        const lastRelease = t - 50;
        input.tick({ pads, now: lastRelease + TAP_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0);
        input.tick({ pads, now: lastRelease + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1);
        assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 30, keys: [], duration: dur }));
    }

    // F1：輕推放開後 100ms 再 skip → 從 skip 起算 249 仍 0、250 恰 1
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        input.tick({ pads, now: 0 });
        right.axes[2] = 0;
        input.tick({ pads, now: 16 });
        const skipAt = 16 + 100;
        input.skip(10, skipAt);
        input.tick({ pads, now: skipAt + TAP_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0, 'skip 後 249ms 仍 0');
        input.tick({ pads, now: skipAt + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1, 'skip 後 250ms 恰 1');
        assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 20, keys: [], duration: dur }));
    }

    // F1：長推放開後 40ms 內 skip → 同樣走 250（從 skip 起算）
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        for (let now = 0; now <= 500; now += 16) input.tick({ pads, now });
        right.axes[2] = 0;
        input.tick({ pads, now: 516 });
        const skipAt = 516 + 40;
        input.skip(10, skipAt);
        input.tick({ pads, now: skipAt + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 0, '長推後 skip 不得走 80ms');
        input.tick({ pads, now: skipAt + TAP_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0);
        input.tick({ pads, now: skipAt + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1, '長推後 skip 從按下起算 250');
    }

    // F2：推 500ms → 0.69 一格 → 0.71 一格 → 放開 → 自最後低於門檻起 80ms 恰 1
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        for (let now = 0; now <= 500; now += 16) input.tick({ pads, now });
        right.axes[2] = 0.69;
        input.tick({ pads, now: 516 });
        right.axes[2] = 0.71;
        input.tick({ pads, now: 532 });
        right.axes[2] = 0;
        const releaseAt = 548;
        input.tick({ pads, now: releaseAt });
        input.tick({ pads, now: releaseAt + HELD_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0, '門檻抖後放開 79ms 仍 0');
        input.tick({ pads, now: releaseAt + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 1, '門檻抖後放開 80ms 恰 1（held 區間未重算）');
    }
});
