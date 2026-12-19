import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createInput, PINCH_TAIL_MS } from '../vr/vr-input.js';
import { EXIT_HOLD_MS } from '../vr/vr-hold.js';
import { TAP_SETTLE_MS } from '../vr/vr-seek.js';
const TAIL = PINCH_TAIL_MS;
function fixture(kind = 'thumb') {
    const calls = { tray: 0, exit: 0, seek: [], zoom: [] };
    const make = (k, hand) => ({ kind: k, hand, pad: { axes: k === 'thumb' ? [] : [0, 0, 0, 0], buttons: Array.from({ length: 10 }, () => ({ pressed: false })) } });
    const pads = [make(kind, 'left'), make('pad', 'right')];
    const input = createInput({ getCurrent: () => 100, getDuration: () => 200, getKeys: () => [],
        seekTo: v => calls.seek.push(v), toggleTray: () => calls.tray++, exit: () => calls.exit++, zoomStep: v => calls.zoom.push(v) });
    const tick = (now, block = false) => input.tick({ pads, now, block });
    const set = (slot, key, value) => { pads[slot].pad.buttons[key].pressed = value; };
    const pulse = (slot, key, now, block = false) => { set(slot, key, true); tick(now, block); set(slot, key, false); tick(now + 1, block); };
    return { calls, pads, input, tick, set, pulse };
}

test('T2a-thumb-actions 連滑累加並保持搖桿的提交時鐘', () => {
    const f = fixture();
    for (const now of [0, 50, 100]) f.pulse(0, 5, now);
    f.tick(100 + TAP_SETTLE_MS - 1); assert.deepEqual(f.calls.seek, []);
    f.tick(100 + TAP_SETTLE_MS + 1); assert.deepEqual(f.calls.seek, [70]);
    f.pulse(0, 6, 500); f.tick(500 + TAP_SETTLE_MS + 1); assert.deepEqual(f.calls.seek, [70, 110]);
    f.pulse(0, 7, 800); f.pulse(0, 8, 820); f.pulse(0, 9, 840);
    assert.deepEqual(f.calls.zoom, [1, -1]); assert.equal(f.calls.tray, 1);
    f.pulse(0, 5, 900, true); f.pulse(0, 9, 920, true);
    f.tick(1300); assert.deepEqual(f.calls.seek, [70, 110]); assert.equal(f.calls.tray, 2);
});

test('T2a-pinch-mute 同格捏住消耗動作且另一手獨立', () => {
    const f = fixture(); f.pads[1].kind = 'thumb';
    f.set(0, 0, true); f.set(0, 5, true); f.tick(0);
    assert.equal(f.input.hudState().seekDelta, 0);
    f.pulse(1, 6, 10); assert.equal(f.input.hudState().seekDelta, 10);
    f.set(0, 0, false); f.tick(20); f.pulse(0, 9, 20 + TAIL - 1);
    assert.equal(f.calls.tray, 0); f.pulse(0, 9, 20 + TAIL + 1);
    assert.equal(f.calls.tray, 1); f.tick(300); assert.deepEqual(f.calls.seek, [110]);
    f.set(0, 5, false); f.tick(301); f.set(0, 5, true); f.tick(302);
    assert.equal(f.input.hudState().seekDelta, -10);
});

test('T2a-thumb-no-ab 空手不觸發 A 或 B，手把對照可退出', () => {
    for (const kind of ['thumb', 'tap', 'pad']) {
        const f = fixture(kind); f.set(0, 5, true); f.tick(0); f.tick(EXIT_HOLD_MS + 1);
        if (kind === 'pad') { assert.notEqual(f.input.hudState().exit, null); assert.equal(f.calls.exit, 1); }
        else { assert.equal(f.input.hudState().exit, null); assert.equal(f.calls.exit, 0); }
        f.set(0, 5, false); f.tick(1100); f.set(0, 4, true); f.tick(1200);
        assert.equal(f.calls.tray, kind === 'pad' ? 1 : 0);
        assert.equal(f.calls.seek.length, kind === 'thumb' ? 1 : 0);
    }
});

test('T2a-rearm 按住跨來源被消耗，放開與未按鍵仍可作用', () => {
    const f = fixture('pad'); f.input.skip(-10, 0); f.input.rearm(0);
    f.set(0, 4, true); f.set(0, 5, true); f.tick(1); f.tick(EXIT_HOLD_MS + 2);
    assert.equal(f.calls.exit, 0); assert.equal(f.calls.tray, 0); assert.deepEqual(f.calls.seek, [90]);
    f.set(0, 4, false); f.set(0, 5, false); f.tick(1100);
    f.set(0, 4, true); f.set(0, 5, true); f.tick(1101); f.tick(1101 + EXIT_HOLD_MS);
    assert.equal(f.calls.tray, 1); assert.equal(f.calls.exit, 1);
    const g = fixture(); g.input.rearm(0); g.tick(0); g.pulse(0, 9, 1); assert.equal(g.calls.tray, 1);
    g.input.rearm(0); g.set(0, 9, true); g.tick(10); assert.equal(g.calls.tray, 1);
    g.set(0, 9, false); g.tick(11); g.pulse(0, 9, 12); assert.equal(g.calls.tray, 2);
});
