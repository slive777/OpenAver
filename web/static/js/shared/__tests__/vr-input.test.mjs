import test from 'node:test';
import assert from 'node:assert/strict';
import { createInput } from '../vr/vr-input.js';
import {
    commitTarget, TAP_SETTLE_MS, HELD_SETTLE_MS,
} from '../vr/vr-seek.js';

function makePad(axes = [0, 0, 0, 0]) {
    return { axes: axes.slice(), buttons: Array.from({ length: 6 }, () => ({ pressed: false })) };
}

function fixture() {
    const calls = { tray: 0, exit: 0, seek: [] };
    const deps = {
        getCurrent: () => 5, getDuration: () => 200, getKeys: () => [],
        seekTo: t => calls.seek.push(t), toggleTray: () => { calls.tray++; }, exit: () => { calls.exit++; },
    };
    return { input: createInput(deps), calls };
}

test('T9-input-map', () => {
    const { input, calls } = fixture();
    const right = makePad(), left = makePad();
    const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];

    right.buttons[4].pressed = true;
    input.tick({ pads, now: 0 }); assert.equal(calls.tray, 1);
    input.tick({ pads, now: 16 }); assert.equal(calls.tray, 1);
    right.buttons[4].pressed = false; input.tick({ pads, now: 32 });
    left.buttons[4].pressed = true;
    input.tick({ pads, now: 48 }); assert.equal(calls.tray, 2);
    left.buttons[4].pressed = false; input.tick({ pads, now: 64 });

    right.buttons[5].pressed = true;
    input.tick({ pads, now: 100 }); input.tick({ pads, now: 500 }); assert.equal(calls.exit, 0);
    right.buttons[5].pressed = false; input.tick({ pads, now: 516 }); assert.equal(calls.exit, 0);
    right.buttons[5].pressed = true;
    input.tick({ pads, now: 2000 }); input.tick({ pads, now: 2999 }); assert.equal(calls.exit, 0);
    input.tick({ pads, now: 3000 }); assert.equal(calls.exit, 1);
    input.tick({ pads, now: 3100 }); assert.equal(calls.exit, 1);
    right.buttons[5].pressed = false; input.tick({ pads, now: 3200 });

    right.axes[2] = 1; right.axes[3] = 0;
    const ySeen = [];
    for (let now = 4000; now <= 4500; now += 16) ySeen.push(input.tick({ pads, now }).y);
    // 0.6 < step → 有效水平放開；本段推住 500ms ≥ HOLD_AS_PUSH → HELD_SETTLE 後提交
    right.axes[2] = 0.6; right.axes[3] = 0.5;
    const releaseAt = 4516;
    input.tick({ pads, now: releaseAt });
    assert.ok(ySeen.every(y => y === 0));
    assert.equal(calls.seek.length, 0);
    input.tick({ pads, now: releaseAt + HELD_SETTLE_MS - 1 });
    assert.equal(calls.seek.length, 0);
    input.tick({ pads, now: releaseAt + HELD_SETTLE_MS });
    assert.equal(calls.seek.length, 1);
    assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 10, keys: [], duration: 200 }));
    input.tick({ pads, now: releaseAt + HELD_SETTLE_MS + 100 }); assert.equal(calls.seek.length, 1);
    right.axes[2] = 0; right.axes[3] = 0; input.tick({ pads, now: releaseAt + HELD_SETTLE_MS + 200 });

    left.axes[2] = 0; left.axes[3] = 1;
    assert.ok(input.tick({ pads, now: 5200 }).y !== 0);
    left.axes[3] = 0; input.tick({ pads, now: 5216 });

    const { input: input2, calls: c2 } = fixture();
    for (const now of [0, 100, 200]) input2.skip(10, now);
    input2.tick({ pads: [null, null], now: 200 + TAP_SETTLE_MS - 1 }); assert.equal(c2.seek.length, 0);
    input2.tick({ pads: [null, null], now: 200 + TAP_SETTLE_MS });
    assert.deepEqual(c2.seek, [commitTarget({ from: 5, sum: 30, keys: [], duration: 200 })]);
    const hs = input.hudState();
    assert.ok('exit' in hs && 'seekDelta' in hs && 'seekTarget' in hs);
});

test('T6a-U3 block：搖桿不 seek／y=0；B 長按仍 exit、A 仍 toggleTray；解除後仍推不突然 seek', () => {
    const { input, calls } = fixture();
    const right = makePad(), left = makePad();
    const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];

    // block 期間推右：不 seek、y=0
    right.axes[2] = 1; right.axes[3] = 0;
    const ys = [];
    for (let now = 0; now <= 500; now += 16) {
        ys.push(input.tick({ pads, now, block: true }).y);
    }
    assert.ok(ys.every((y) => y === 0), 'block 期間 y 恆 0');
    assert.equal(calls.seek.length, 0, 'block 期間不 seek');
    assert.equal(input.hudState().seekDelta, 0);

    // block 期間 A 仍有效
    right.axes[2] = 0;
    right.buttons[4].pressed = true;
    input.tick({ pads, now: 600, block: true });
    assert.equal(calls.tray, 1, 'block 期間 A 仍 toggleTray');
    right.buttons[4].pressed = false;
    input.tick({ pads, now: 616, block: true });

    // block 期間 B 長按仍 exit
    right.buttons[5].pressed = true;
    input.tick({ pads, now: 2000, block: true });
    input.tick({ pads, now: 2999, block: true });
    assert.equal(calls.exit, 0);
    input.tick({ pads, now: 3000, block: true });
    assert.equal(calls.exit, 1, 'block 期間 B 長按仍 exit');
    right.buttons[5].pressed = false;
    input.tick({ pads, now: 3016, block: true });

    // block 期間一直推右，解除後 100ms 內 seek 0 次（disarmed）
    right.axes[2] = 1; right.axes[3] = 0;
    for (let now = 4000; now <= 4500; now += 16) {
        input.tick({ pads, now, block: true });
    }
    const leaveAt = 4516;
    input.tick({ pads, now: leaveAt, block: false });
    for (let now = leaveAt + 16; now <= leaveAt + 100; now += 16) {
        input.tick({ pads, now, block: false });
    }
    assert.equal(calls.seek.length, 0, 'block 結束後仍推著不突然 seek');
});

test('T13fix-input-reset-on-part-change', () => {
    let current = 5;
    const calls = { seek: [] };
    const deps = {
        getCurrent: () => current, getDuration: () => 200, getKeys: () => [],
        seekTo: t => calls.seek.push(t), toggleTray: () => {}, exit: () => {},
    };
    const input = createInput(deps);
    const right = makePad(), left = makePad();
    const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];

    right.axes[2] = 1; right.axes[3] = 0;
    input.tick({ pads, now: 0 });
    assert.equal(input.hudState().seekTarget, 15);
    assert.equal(calls.seek.length, 0);

    current = 100;
    input.reset();
    assert.equal(input.hudState().seekTarget, null);

    // reset 後搖桿仍推著 → 一直不累加（需回中心才重新開始）
    for (let now = 16; now <= 1000; now += 16) input.tick({ pads, now });
    assert.equal(calls.seek.length, 0);
    assert.equal(input.hudState().seekTarget, null);

    right.axes[2] = 0.35; right.axes[3] = 0;
    input.tick({ pads, now: 1016 });

    right.axes[2] = 1; right.axes[3] = 0;
    input.tick({ pads, now: 1032 });
    assert.equal(input.hudState().seekTarget, 110);
    assert.equal(calls.seek.length, 0);

    right.axes[2] = 0.35; right.axes[3] = 0;
    const releaseAt = 1048;
    input.tick({ pads, now: releaseAt });
    input.tick({ pads, now: releaseAt + TAP_SETTLE_MS - 1 });
    assert.equal(calls.seek.length, 0);
    input.tick({ pads, now: releaseAt + TAP_SETTLE_MS });
    assert.equal(calls.seek.length, 1);
    assert.equal(calls.seek[0], commitTarget({ from: 100, sum: 10, keys: [], duration: 200 }));

    const calls2 = { seek: [] };
    const input2 = createInput({
        getCurrent: () => 5, getDuration: () => 200, getKeys: () => [],
        seekTo: t => calls2.seek.push(t), toggleTray: () => {}, exit: () => {},
    });
    input2.skip(10, 0);
    assert.equal(input2.hudState().seekTarget, 15);
    input2.reset();
    assert.equal(input2.hudState().seekTarget, null);
    input2.tick({ pads: [null, null], now: 400 });
    input2.tick({ pads: [null, null], now: 1000 });
    assert.equal(calls2.seek.length, 0);
});

test('BR1-reset-before-manual-seek', () => {
    const { input, calls } = fixture();
    input.skip(10, 0);
    assert.equal(input.hudState().seekTarget, 15);
    assert.equal(calls.seek.length, 0);
    input.reset();
    assert.equal(input.hudState().seekTarget, null);
    input.tick({ pads: [null, null], now: 400 });
    assert.equal(calls.seek.length, 0);
    input.tick({ pads: [null, null], now: 1000 });
    assert.equal(calls.seek.length, 0);
});

test('T2-F3 不誤判長推與兩手：三短推 250ms、兩手末放、斜推 y=0、reset 不重累加', () => {
    const dur = 200;

    // 三次短推不被當長推：最後放開後 250ms 才提交、之前 0 次
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        let t = 0;
        for (let i = 0; i < 3; i++) {
            right.axes[2] = 1; right.axes[3] = 0;
            input.tick({ pads, now: t });
            t += 16;
            right.axes[2] = 0;
            input.tick({ pads, now: t });
            t += 50;
        }
        const lastRelease = t - 50;
        // 若誤判長推會在 lastRelease+80 提交
        input.tick({ pads, now: lastRelease + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 0, '三短推不得在 80ms 提交');
        input.tick({ pads, now: lastRelease + TAP_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0);
        input.tick({ pads, now: lastRelease + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1);
        assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 30, keys: [], duration: dur }));
    }

    // 兩手同推：最後一支放開才計時
    {
        const { input, calls } = fixture();
        const right = makePad([0, 0, 1, 0]), left = makePad([0, 0, 1, 0]);
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        for (let now = 0; now <= 400; now += 16) input.tick({ pads, now });
        left.axes[2] = 0;
        input.tick({ pads, now: 416 });
        input.tick({ pads, now: 416 + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 0, '左手放開、右手仍推 → 不提交');
        right.axes[2] = 0;
        const last = 500;
        input.tick({ pads, now: last });
        input.tick({ pads, now: last + HELD_SETTLE_MS - 1 });
        assert.equal(calls.seek.length, 0);
        input.tick({ pads, now: last + HELD_SETTLE_MS });
        assert.equal(calls.seek.length, 1, '最後一支放開後才提交');
    }

    // 斜推放手：滑出水平門檻＝放開，上下量恆 0
    {
        const { input, calls } = fixture();
        const right = makePad(), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        right.axes[2] = 1; right.axes[3] = 0;
        const ys = [];
        for (let now = 0; now <= 200; now += 16) ys.push(input.tick({ pads, now }).y);
        // 斜推但仍在水平鎖：x 降到門檻下、y 給斜量
        right.axes[2] = 0.5; right.axes[3] = 0.8;
        const releaseAt = 216;
        ys.push(input.tick({ pads, now: releaseAt }).y);
        assert.ok(ys.every(y => y === 0), '水平鎖期間上下量恆 0');
        input.tick({ pads, now: releaseAt + TAP_SETTLE_MS });
        assert.equal(calls.seek.length, 1, '斜推滑出水平門檻＝放開並提交');
    }

    // reset 後搖桿仍推著不重新累加
    {
        const { input, calls } = fixture();
        const right = makePad([0, 0, 1, 0]), left = makePad();
        const pads = [{ pad: left, hand: 'left' }, { pad: right, hand: 'right' }];
        input.tick({ pads, now: 0 });
        assert.equal(input.hudState().seekDelta, 10);
        input.reset();
        for (let now = 16; now <= 500; now += 16) input.tick({ pads, now });
        assert.equal(calls.seek.length, 0);
        assert.equal(input.hudState().seekDelta, 0);
    }
});
