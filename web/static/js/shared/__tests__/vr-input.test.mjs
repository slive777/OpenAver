import test from 'node:test';
import assert from 'node:assert/strict';
import { createInput } from '../vr/vr-input.js';
import { commitTarget } from '../vr/vr-seek.js';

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
    right.axes[2] = 0.6; right.axes[3] = 0.5;
    for (let now = 4516; now <= 4899; now += 16) ySeen.push(input.tick({ pads, now }).y);
    assert.ok(ySeen.every(y => y === 0));
    assert.equal(calls.seek.length, 0);
    input.tick({ pads, now: 4900 });
    assert.equal(calls.seek.length, 1);
    assert.equal(calls.seek[0], commitTarget({ from: 5, sum: 10, keys: [], duration: 200 }));
    input.tick({ pads, now: 5000 }); assert.equal(calls.seek.length, 1);
    right.axes[2] = 0; right.axes[3] = 0; input.tick({ pads, now: 5100 });

    left.axes[2] = 0; left.axes[3] = 1;
    assert.ok(input.tick({ pads, now: 5200 }).y !== 0);
    left.axes[3] = 0; input.tick({ pads, now: 5216 });

    const { input: input2, calls: c2 } = fixture();
    for (const now of [0, 100, 200]) input2.skip(10, now);
    input2.tick({ pads: [null, null], now: 599 }); assert.equal(c2.seek.length, 0);
    input2.tick({ pads: [null, null], now: 600 });
    assert.deepEqual(c2.seek, [commitTarget({ from: 5, sum: 30, keys: [], duration: 200 })]);
    const hs = input.hudState();
    assert.ok('exit' in hs && 'seekDelta' in hs && 'seekTarget' in hs);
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
    input.tick({ pads, now: 1048 });
    input.tick({ pads, now: 1431 });
    assert.equal(calls.seek.length, 0);
    input.tick({ pads, now: 1432 });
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
