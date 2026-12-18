// TASK-224a-T5 tray behavior.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createTray } from '../vr/vr-tray.js';

const measureText = (text, px) => text.length * px * 0.6;
const state = (extra = {}) => ({ vr: true, partCount: 3, partIndex: 1, paused: false,
    ended: false, current: 20, duration: 100, curve: 0, swap: false, hover: null,
    hoverFrac: null, pressed: null, mark: null, scrub: null, seekTarget: null,
    title: 'ABC-001', ...extra });
function setup(t = (k) => k) {
    const calls = [];
    const ctx = new Proxy({ globalAlpha: 1, measureText: (s) => ({ width: measureText(s, 30) }) }, {
        get(target, key) {
            if (key in target) return target[key];
            return (...args) => { calls.push({ name: key, args, color: target.fillStyle, align: target.textAlign }); };
        },
        set(target, key, value) { target[key] = value; return true; },
    });
    const tray = createTray({ ctx, Path2D: class {}, t, measureText });
    return { tray, calls };
}
const uv = (r, L) => ({ x: (r.x + r.w / 2) / L.size.w, y: 1 - (r.y + r.h / 2) / L.size.h });

test('T5-draw buttons, help, scrub and mark', async () => {
    const { TRAY_COLORS: colors } = await import('../vr/vr-tray.js');
    const { tray, calls } = setup();
    tray.show(0);
    assert.equal(tray.draw(state(), 0), true);
    for (const vr of [true, false]) {
        const s = state({ vr, partCount: vr ? 3 : 1 });
        tray.draw(s, 300);
        for (const b of tray.layout().buttons) {
            calls.length = 0;
            assert.equal(tray.draw({ ...s, hover: b.id }, 600), true);
            assert.equal(tray.hit(uv(b, tray.layout())), b.id);
            assert.ok(calls.some((c, i) => c.name === 'roundRect' && c.args.slice(0, 4).every((v, j) => v === [b.x, b.y, b.w, b.h][j]) && calls[i + 1]?.name === 'fill'));
        }
    }
    calls.length = 0;
    tray.draw(state({ scrub: { frac: 0.7, from: 20 }, mark: 35 }), 1000);
    const L = tray.layout();
    assert.ok(calls.some((c, i) => c.name === 'roundRect' && c.args[0] === L.bar.x && Math.abs(c.args[2] - L.bar.w * 0.7) < 1 && calls[i + 1]?.color === colors.ink));
    assert.ok(calls.some((c) => c.name === 'fillText' && String(c.args[0]).includes('+0:50')));
    assert.ok(calls.some((c) => c.name === 'fillText' && c.args[0] === 'showcase.vr_player.mark'));
    assert.ok(calls.some((c) => c.name === 'arc'));
    assert.ok(calls.filter((c) => c.name === 'stroke').length >= 5);
    const helpBoxes = calls.filter((c, i) => c.name === 'roundRect' && calls[i + 1]?.name === 'stroke' && c.args[1] >= L.help.y);
    assert.equal(helpBoxes.length, 5);
    for (const c of helpBoxes) assert.ok(c.args[0] + c.args[2] <= L.help.x + L.help.w);
    const underlines = calls.filter((c, i) => c.name === 'roundRect' && c.args[3] === 5 && calls[i + 1]?.color === colors.ink);
    assert.equal(underlines.length, 2);
    for (const [vr, swap, count] of [[true, true, 3], [true, false, 2], [false, false, 1]]) {
        calls.length = 0;
        tray.draw(state({ vr, swap }), 1050);
        assert.equal(calls.filter((c, i) => c.name === 'roundRect' && c.args[3] <= 8 && calls[i + 1]?.name === 'fill' && calls[i + 1]?.color === colors.ink && c.args[1] >= 200).length, count);
    }
    const long = setup(() => '很長的中文與English說明文字'.repeat(4));
    long.tray.show(0); long.tray.draw(state(), 0);
    const help = long.tray.layout().help, number = long.tray.layout().number;
    for (const c of long.calls.filter((x) => x.name === 'fillText' && x.args[2] === help.y + help.h / 2 && x.args[1] < number.x)) {
        const right = c.args[1] + c.args[3] * (c.align === 'center' ? 0.5 : c.align === 'right' ? 0 : 1);
        assert.ok(right <= help.x + help.w && right <= number.x);
    }
    for (const c of calls.filter((x) => x.name === 'roundRect')) {
        const [x, y, w, h] = c.args;
        assert.ok(x >= 0 && y >= 0 && x + w <= L.size.w && y + h <= L.size.h);
    }
    for (const frac of [0, 1]) {
        calls.length = 0;
        tray.draw(state({ scrub: { frac, from: 20 } }), 1100 + frac * 100);
        for (const c of calls.filter((x) => x.name === 'roundRect')) {
            const [x, y, w, h] = c.args;
            assert.ok(x >= 0 && y >= 0 && x + w <= L.size.w && y + h <= L.size.h);
        }
    }
});

test('T5-lifecycle auto hide, entry and redraw throttle', () => {
    const { tray } = setup();
    tray.enter(0);
    assert.equal(tray.visible(), true);
    tray.tick(3999, { playing: true, pointed: false, dragging: false });
    assert.equal(tray.visible(), true);
    tray.tick(10000, { playing: false, pointed: false, dragging: false });
    assert.equal(tray.visible(), true);
    tray.tick(11000, { playing: true, pointed: false, dragging: false });
    tray.tick(14999, { playing: true, pointed: false, dragging: false });
    assert.equal(tray.visible(), true);
    tray.tick(15000, { playing: true, pointed: false, dragging: false });
    assert.equal(tray.visible(), false);
    tray.enter(16000);
    assert.equal(tray.visible(), false);
    tray.toggle(17000);
    tray.tick(20000, { playing: true, pointed: true, dragging: false });
    tray.tick(21000, { playing: true, pointed: false, dragging: true });
    tray.tick(22000, { playing: true, pointed: false, dragging: false });
    tray.tick(25999, { playing: true, pointed: false, dragging: false });
    assert.equal(tray.visible(), true);
    tray.tick(26000, { playing: true, pointed: false, dragging: false });
    assert.equal(tray.visible(), false);
    tray.toggle(27000);
    const s = state({ scrub: { frac: 0.5, from: 20 } });
    assert.equal(tray.draw(s, 27000), true);
    assert.equal(tray.draw({ ...s, scrub: { ...s.scrub, frac: 0.6 } }, 27010), false);
    assert.equal(tray.draw({ ...s, scrub: { ...s.scrub, frac: 0.6 } }, 27033), true);
    const hoverBar = state({ hover: 'bar', hoverFrac: 0.3 });
    assert.equal(tray.draw(hoverBar, 27100), true);
    assert.equal(tray.draw({ ...hoverBar, hoverFrac: 0.4 }, 27110), false);
    assert.equal(tray.draw({ ...hoverBar, hoverFrac: 0.5 }, 27133), true);
    assert.equal(tray.draw(state({ hover: 'play' }), 27140), true);
    assert.equal(tray.draw(state({ hover: 'bar', hoverFrac: 0.7 }), 27200), true);
    assert.equal(tray.draw(state({ hover: 'bar', hoverFrac: 0.8 }), 27210), false);
    assert.equal(tray.draw(state({ hover: 'bar', hoverFrac: 0.8 }), 27243), true);
    tray.toggle(28000);
    assert.equal(tray.visible(), false);
});

test('T5-ray continues beyond edges and hits buttons', () => {
    const { tray } = setup();
    tray.show(0);
    tray.draw(state(), 0);
    const L = tray.layout();
    const pose = { center: { x: 0, y: 0, z: -1 }, right: { x: 1, y: 0, z: 0 }, up: { x: 0, y: 1, z: 0 } };
    const ray = (u, v) => ({ origin: { x: (u - 0.5) * 1.3, y: (v - 0.5) * 1.3 * 528 / 1920, z: 0 }, dir: { x: 0, y: 0, z: -1 } });
    const center = uv(L.bar, L);
    assert.ok(Math.abs(tray.rayToTray(ray(center.x, center.y), pose).frac - 0.5) < 1e-9);
    assert.equal(tray.rayToTray(ray(-2, center.y), pose).frac, 0);
    assert.equal(tray.rayToTray(ray(3, center.y), pose).frac, 1);
    assert.equal(tray.rayToTray({ origin: { x: 0, y: 0, z: 0 }, dir: { x: 1, y: 0, z: 0 } }, pose).valid, false);
    assert.equal(tray.rayToTray({ origin: { x: 0, y: 0, z: 0 }, dir: { x: 0, y: 0, z: 1 } }, pose).valid, false);
    const b = L.buttons[0], p = uv(b, L);
    assert.equal(tray.hit(tray.rayToTray(ray(p.x, p.y), pose).uv), b.id);
});
