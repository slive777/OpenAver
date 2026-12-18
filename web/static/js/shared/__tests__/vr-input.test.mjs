import test from 'node:test';
import assert from 'node:assert/strict';
import { createInput } from '../vr/vr-input.js';
import { createPanel, videoMemoryKey, readMemory, writeMemory } from '../vr/vr-panel.js';
import { commitTarget } from '../vr/vr-seek.js';

function fixture() {
    const calls = { seek: [], flash: [], show: 0, summon: 0, play: 0, center: 0, adjust: [] };
    const deps = { getCurrent: () => 5, getDuration: () => 200, getKeys: () => [], seekTo: t => calls.seek.push(t), flash: t => calls.flash.push(t), show: () => calls.show++, summon: () => calls.summon++, isPanelVisible: () => false, touchPanel() {}, togglePlay: () => calls.play++, recenter: () => calls.center++, adjust: y => calls.adjust.push(y), t: k => k };
    const pad = { axes: [1, 1, 0, 0], buttons: Array.from({ length: 6 }, (_, i) => ({ pressed: i < 4 })) };
    return { input: createInput(deps), calls, pad, deps };
}

test('T7b-input-map-and-hold', () => {
    const { input, calls, pad } = fixture();
    pad.axes[2] = 1;
    for (let now = 0; now <= 2000; now += 16) input.tick({ pads: [pad], now, dt: 16 });
    assert.equal(calls.seek.length, 0);
    pad.axes[2] = 0; input.tick({ pads: [pad], now: 2016, dt: 16 });
    input.tick({ pads: [pad], now: 2399, dt: 16 }); assert.equal(calls.seek.length, 0);
    input.tick({ pads: [pad], now: 2400, dt: 1 });
    assert.deepEqual(calls.seek, [commitTarget({ from: 5, sum: 70, keys: [], duration: 200 })]);
    for (let i = 1; i <= 30; i++) input.tick({ pads: [pad], now: 2400 + i * 16, dt: 16 });
    assert.equal(calls.seek.length, 1);
    pad.buttons[4].pressed = true; input.tick({ pads: [pad], now: 3000, dt: 16 }); input.tick({ pads: [pad], now: 3016, dt: 16 }); assert.equal(calls.play, 1);
    pad.buttons[5].pressed = true; input.tick({ pads: [pad], now: 3100, dt: 16 }); input.tick({ pads: [pad], now: 3599, dt: 16 }); assert.equal(calls.center, 0);
    input.tick({ pads: [pad], now: 3600, dt: 1 }); input.tick({ pads: [pad], now: 4200, dt: 16 }); assert.equal(calls.center, 1);
    pad.buttons[5].pressed = false; input.tick({ pads: [pad], now: 4216, dt: 16 }); pad.buttons[5].pressed = true; input.tick({ pads: [pad], now: 4232, dt: 16 }); input.tick({ pads: [pad], now: 4732, dt: 16 }); assert.equal(calls.center, 2);
    pad.axes[3] = 1; input.tick({ pads: [pad], now: 4750, dt: 16 }); assert.ok(calls.adjust.length);
});

test('T7b-skip-no-summon', () => {
    const { input, calls, pad, deps } = fixture();
    deps.hitPanel = point => point.x > 0 ? 'seek_p10' : 'seek_m10';
    deps.activate = (id, now) => input.skip(id === 'seek_p10' ? 10 : -10, now);
    for (const now of [0, 100, 200]) { input.selectStart({ x: 1, y: 0 }); input.selectEnd({ x: 1, y: 0 }, now); }
    input.tick({ pads: [pad], now: 600, dt: 16 }); assert.deepEqual(calls.seek, [commitTarget({ from: 5, sum: 30, keys: [], duration: 200 })]);
    input.selectStart({ x: -1, y: 0 }); input.selectEnd({ x: -1, y: 0 }, 650);
    pad.axes[2] = 1; input.tick({ pads: [pad], now: 700, dt: 16 }); pad.axes[2] = 0;
    pad.buttons[4].pressed = true; pad.buttons[5].pressed = true; input.tick({ pads: [pad], now: 716, dt: 16 }); input.tick({ pads: [pad], now: 1216, dt: 16 });
    assert.equal(calls.show, 0); assert.equal(calls.summon, 0); assert.ok(calls.flash.length >= 7); assert.equal(calls.play, 1); assert.equal(calls.center, 1);
});

test('T7b-panel-hit-matches-draw', () => {
    const ctx = { font: '', measureText(text) { return { width: text.length * parseInt(this.font, 10) * 0.45 }; }, fillRect() {}, clearRect() {}, fillText() {} };
    const panel = createPanel({ ctx, width: 1200, height: 500, t: key => key.includes('swap') ? '左右の目を入れ替え' : key.includes('ab_cancel') ? 'Cancel A-B' : 'Swap eyes' });
    panel.draw({ more: true, vr: true, abState: 'ab' });
    const rects = panel.rects(); assert.ok(rects.length > 8); assert.ok(rects.some(r => r.fontPx < 30));
    for (const r of rects) { assert.equal(r.overflow, false); assert.equal(panel.hit({ x: (r.x + r.w / 2) / 1200, y: 1 - (r.y + r.h / 2) / 500 }), r.id); }
    assert.equal(panel.hit({ x: 0, y: 0 }), null);
    assert.equal(videoMemoryKey('/a'), videoMemoryKey('/a')); assert.notEqual(videoMemoryKey('/a'), videoMemoryKey('/b'));
    const data = new Map(), storage = { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value) };
    const parts = [{ url: '/api/gallery/video?path=%2Fa' }, { url: '/api/gallery/video?path=%2Fb' }];
    writeMemory(storage, videoMemoryKey('/a', parts), { swap: true });
    assert.equal(readMemory(storage, videoMemoryKey('/b', parts)).swap, true);
    const broken = { getItem() { throw Error('unavailable'); }, setItem() { throw Error('unavailable'); } };
    assert.deepEqual(readMemory(broken, 'key'), {}); assert.doesNotThrow(() => writeMemory(broken, 'key', {}));
    assert.deepEqual(readMemory(null, 'key'), {}); assert.doesNotThrow(() => writeMemory(null, 'key', {}));
});
