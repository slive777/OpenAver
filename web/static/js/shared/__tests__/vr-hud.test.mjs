// TASK-224a-T6 HUD priority, text, and ring.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    createHud, formatHudSeek, HUD_CANVAS, LOADING_HUD_DELAY_MS,
} from '../vr/vr-hud.js';

const STRINGS = {
    'showcase.vr_player.hud_seek_sec': '{delta} 秒 → {time}',
    'showcase.vr_player.hud_seek_clock': '{delta} → {time}',
    'showcase.vr_player.hud_exit': '按住 {key} 退出播放',
    'showcase.vr_player.loading': '載入中…',
    'showcase.vr_player.unplayable': '這部播不了',
};
const t = (key) => STRINGS[key] ?? key;
const measureText = (text, px) => text.length * px * 0.6;

function setup() {
    const calls = [];
    const ctx = new Proxy({ globalAlpha: 1, measureText: (s) => ({ width: measureText(s, 30) }) }, {
        get(target, key) {
            if (key in target) return target[key];
            return (...args) => { calls.push({ name: key, args, color: target.fillStyle, stroke: target.strokeStyle }); };
        },
        set(target, key, value) { target[key] = value; return true; },
    });
    const hud = createHud({ ctx, t, measureText });
    return { hud, calls, ctx };
}

const base = (extra = {}) => ({
    trayVisible: false, seekDelta: null, seekTarget: null, exit: null, seeking: false, ...extra,
});

test('T6-priority', () => {
    const { hud } = setup();
    const both = base({
        seekDelta: 30, seekTarget: 2560, exit: { key: 'B', progress: 0.4 }, seeking: true,
    });
    // seeking continuous from 1000 so loading would qualify at 1300
    hud.model(both, 1000);
    assert.equal(hud.model(both, 1300).mode, 'exit');

    const noExit = { ...both, exit: null };
    assert.equal(hud.model(noExit, 1400).mode, 'seek');
    assert.equal(hud.model(noExit, 1400).text, '+30 秒 → 0:42:40');

    const onlyLoading = base({ seeking: true });
    const { hud: h2 } = setup();
    h2.model(onlyLoading, 1000);
    assert.equal(h2.model(onlyLoading, 1299).mode, null);
    assert.equal(h2.model(onlyLoading, 1300).mode, 'loading');
    assert.equal(h2.model(onlyLoading, 1300).text, '載入中…');

    // mid-reset: seeking false one frame then true again → timer restarts
    const { hud: h3 } = setup();
    h3.model(base({ seeking: true }), 1000);
    assert.equal(h3.model(base({ seeking: true }), 1200).mode, null);
    h3.model(base({ seeking: false }), 1210);
    h3.model(base({ seeking: true }), 1220);
    assert.equal(h3.model(base({ seeking: true }), 1519).mode, null);
    assert.equal(h3.model(base({ seeking: true }), 1520).mode, 'loading');

    // tray open suppresses seek; without exit/loading → null
    assert.equal(hud.model(base({ trayVisible: true, seekDelta: 30, seekTarget: 2560 }), 0).mode, null);
    assert.equal(hud.model(base({ seekDelta: 0, seekTarget: 2560 }), 0).mode, null);
    assert.equal(hud.model(base({ seekDelta: null, seekTarget: 2560 }), 0).mode, null);

    // priority chain without simultaneous seeking start: exit > seek > loading
    const { hud: h4 } = setup();
    h4.model(base({ seeking: true }), 0);
    const at = LOADING_HUD_DELAY_MS;
    assert.equal(h4.model(base({
        trayVisible: false, seekDelta: 30, seekTarget: 2560,
        exit: { key: 'Y', progress: 0.2 }, seeking: true,
    }), at).mode, 'exit');
    assert.equal(h4.model(base({
        trayVisible: false, seekDelta: 30, seekTarget: 2560, exit: null, seeking: true,
    }), at).mode, 'seek');
    assert.equal(h4.model(base({ seeking: true }), at).mode, 'loading');
});

test('T6-text-ring', () => {
    assert.equal(formatHudSeek(30, 2560, t), '+30 秒 → 0:42:40');
    assert.equal(formatHudSeek(-30, 2560, t), '-30 秒 → 0:42:40');
    assert.equal(formatHudSeek(90, 2650, t), '+1:30 → 0:44:10');
    assert.equal(formatHudSeek(60, 2560, t), '+1:00 → 0:42:40');

    const { hud, calls } = setup();
    const exitY = base({ exit: { key: 'Y', progress: 0.6 } });
    const r1 = hud.draw(exitY, 0);
    assert.equal(r1.mode, 'exit');
    assert.ok(r1.text.includes('Y'));
    assert.equal(r1.redrawn, true);

    const arcs = calls.filter((c) => c.name === 'arc');
    assert.ok(arcs.length >= 2);
    const fg = arcs[arcs.length - 1];
    const start = -Math.PI / 2;
    const end = start + Math.PI * 2 * 0.6;
    assert.equal(fg.args[3], start);
    assert.equal(fg.args[4], end);

    calls.length = 0;
    const r2 = hud.draw(exitY, 10);
    assert.equal(r2.redrawn, false);
    assert.equal(calls.length, 0);

    calls.length = 0;
    const r3 = hud.draw(base({ exit: { key: 'B', progress: 0.7 } }), 20);
    assert.equal(r3.redrawn, true);
    assert.ok(r3.text.includes('B'));

    // seek draw: no ring, fillText maxWidth, coords in canvas
    calls.length = 0;
    const seek = hud.draw(base({ seekDelta: 30, seekTarget: 2560 }), 30);
    assert.equal(seek.mode, 'seek');
    assert.equal(seek.text, '+30 秒 → 0:42:40');
    assert.equal(calls.filter((c) => c.name === 'arc').length, 0);
    const fills = calls.filter((c) => c.name === 'fillText');
    assert.ok(fills.length >= 1);
    for (const c of fills) {
        assert.equal(c.args.length, 4);
        assert.ok(Number.isFinite(c.args[3]));
        assert.ok(c.args[1] >= 0 && c.args[1] <= HUD_CANVAS.w);
        assert.ok(c.args[2] >= 0 && c.args[2] <= HUD_CANVAS.h);
    }
    for (const c of calls.filter((c) => c.name === 'roundRect')) {
        const [x, y, w, h] = c.args;
        assert.ok(x >= 0 && y >= 0 && x + w <= HUD_CANVAS.w && y + h <= HUD_CANVAS.h);
    }

    // null mode clears and does not draw
    calls.length = 0;
    const none = hud.draw(base(), 40);
    assert.deepEqual(none, { mode: null, text: '', redrawn: false, loading: false });
    assert.equal(calls.length, 0);
});

test('T6b-U1 notice priority and tray gating', () => {
    const { hud } = setup();

    // exit > notice > seek > loading
    assert.equal(hud.model(base({
        notice: 'unplayable', seekDelta: 30, seekTarget: 100,
        exit: { key: 'B', progress: 0.5 }, seeking: true,
    }), 0).mode, 'exit');

    assert.equal(hud.model(base({
        notice: 'unplayable', seekDelta: 30, seekTarget: 100, seeking: true,
    }), 0).mode, 'notice');
    assert.equal(hud.model(base({
        notice: 'unplayable', seekDelta: 30, seekTarget: 100, seeking: true,
    }), 0).text, '這部播不了');

    const { hud: hSeek } = setup();
    hSeek.model(base({ seeking: true, notice: null }), 0);
    assert.equal(hSeek.model(base({
        seeking: true, seekDelta: 30, seekTarget: 100, notice: null,
    }), LOADING_HUD_DELAY_MS).mode, 'seek');

    const { hud: hLoad } = setup();
    hLoad.model(base({ seeking: true, notice: 'loading' }), 0);
    assert.equal(hLoad.model(base({ seeking: true, notice: 'loading' }), 0).mode, 'loading');
    assert.equal(hLoad.model(base({ seeking: true, notice: 'loading' }), 0).text, '載入中…');

    // 托盤開著：notice／pending-loading 不出 HUD
    assert.equal(hud.model(base({
        trayVisible: true, notice: 'unplayable',
    }), 0).mode, null);
    assert.equal(hud.model(base({
        trayVisible: true, notice: 'loading',
    }), 0).mode, null);

});

test('T4a-H1', () => {
    const { hud } = setup();
    const open = base({ trayVisible: true, seeking: true });
    hud.model(open, 1000);
    const mid = hud.model(open, 1300);
    assert.notEqual(mid.mode, 'loading');
    assert.equal(mid.loading, true);

    const closed = base({ trayVisible: false, seeking: true });
    const { hud: h3 } = setup();
    h3.model(closed, 1000);
    assert.equal(h3.model(closed, 1300).mode, 'loading');
    assert.equal(h3.model(closed, 1300).loading, true);
});

test('T1-hud-zoom priority and tray visibility', () => {
    const { hud } = setup();
    const zoom = base({ zoomHint: '120%', seeking: true });
    hud.model(zoom, 0);
    assert.equal(hud.model(zoom, 300).mode, 'zoom');
    assert.equal(hud.model(zoom, 300).text, '120%');
    assert.equal(hud.model({ ...zoom, exit: { key: 'B', progress: 0.5 } }, 300).mode, 'exit');
    assert.equal(hud.model({ ...zoom, notice: 'unplayable' }, 300).mode, 'notice');
    assert.equal(hud.model({ ...zoom, seekDelta: 10, seekTarget: 20 }, 300).mode, 'seek');
    assert.equal(hud.model({ ...zoom, trayVisible: true, seeking: false }, 300).mode, null);
});
