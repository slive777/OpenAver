import test from 'node:test';
import assert from 'node:assert/strict';
import { createGestures } from '../vr/vr-gesture.js';

test('T8b-gesture-classify', () => {
    let hit = null, angle = 0, frac = 0.2, current = 40, view = { yaw: 0, tilt: 0 };
    let plays = 0, runs = 0, seeks = 0;
    const g = createGestures({ hitId: () => hit, dir: () => ({ x: -Math.sin(angle), y: 0, z: -Math.cos(angle) }),
        frac: () => frac, getView: () => view, setView: v => { view = v; }, getCurrent: () => current,
        getDuration: () => 120, getKeys: () => [], seekTo: t => { current = t; seeks++; },
        run: () => { runs++; return true; }, togglePlay: () => { plays++; } });
    assert.equal(g.dragging(), false);
    g.press(0, 0); g.release(0, 1); assert.equal(plays, 1);
    assert.equal(g.dragging(), false);
    g.press(0, 2); angle = 0.2; g.frame(3); assert.ok(Math.abs(view.yaw - 0.2) < 0.001);
    assert.equal(g.dragging(), true);
    angle = 0; g.frame(4); g.release(0, 5); assert.equal(plays, 1);
    assert.equal(g.dragging(), false);
    hit = 'play'; g.press(0, 6); assert.equal(runs, 1); g.release(0, 7);
    assert.equal(g.dragging(), false);
    hit = 'bar'; g.press(0, 8); frac = 0.8; hit = null; g.frame(9); g.release(0, 10);
    assert.equal(seeks, 1); assert.equal(g.mark(), 40);
    assert.equal(g.dragging(), false);
    hit = 'bar'; g.press(0, 11); g.cancel(0); g.release(0, 12);
    assert.equal(seeks, 1); assert.equal(g.scrub(), null); assert.equal(g.pressed(), null);
    assert.equal(g.dragging(), false);
    hit = null; view = { yaw: 0, tilt: 0 };
    for (let n = 0; n < 10; n++) {
        angle = 0; g.press(0, 100 + n * 3); angle = 0.04; g.frame(101 + n * 3); g.release(0, 102 + n * 3);
    }
    assert.equal(view.yaw, 0); assert.equal(view.tilt, 0);
});

test('T9a-P2 swallow wall/still; null still toggles; sim:i runs once', () => {
    let hit = null, angle = 0, view = { yaw: 0, tilt: 0 }, plays = 0, runs = 0, runArgs = [];
    const nop = () => {};
    const g = createGestures({ hitId: () => hit, dir: () => ({ x: -Math.sin(angle), y: 0, z: -Math.cos(angle) }),
        frac: () => 0.2, getView: () => view, setView: v => { view = v; }, getCurrent: () => 40,
        getDuration: () => 120, getKeys: () => [], seekTo: nop,
        run: (id) => { runs++; runArgs.push(id); return true; }, togglePlay: () => { plays++; } });
    for (const id of ['wall', 'still']) {
        hit = id; angle = 0; g.press(0, 0); angle = 0.3; g.frame(); g.release(0);
        assert.equal(plays, 0); assert.equal(view.yaw, 0); assert.equal(runs, 0);
    }
    hit = null; angle = 0; g.press(0, 2); g.release(0); assert.equal(plays, 1);
    hit = 'sim:3'; g.press(0, 3); g.release(0);
    assert.equal(runs, 1); assert.deepEqual(runArgs, ['sim:3']); assert.equal(plays, 1);
});

test('BR1-F2 canSeek gates bar/mark; absent canSeek still seeks', () => {
    let hit = 'bar', frac = 0.5, current = 2400, seekable = false;
    let seeks = 0, plays = 0, runs = 0, view = { yaw: 0, tilt: 0 }, angle = 0;
    const g = createGestures({
        hitId: () => hit,
        dir: () => ({ x: -Math.sin(angle), y: 0, z: -Math.cos(angle) }),
        frac: () => frac, getView: () => view, setView: v => { view = v; },
        getCurrent: () => current, getDuration: () => 7200, getKeys: () => [],
        seekTo: t => { current = t; seeks++; },
        run: () => { runs++; return true; }, togglePlay: () => { plays++; },
        canSeek: () => seekable,
    });

    // Seed a mark via a legitimate seek while idle.
    seekable = true;
    hit = 'bar'; current = 2400; frac = 4800 / 7200;
    g.press(0, 0); g.release(0, 1);
    assert.equal(seeks, 1); assert.equal(g.mark(), 2400);
    current = 4800;

    // !canSeek: mark click must not rewrite mark or seek.
    seekable = false;
    hit = 'mark';
    const markBefore = g.mark();
    const seeksBefore = seeks;
    g.press(0, 2); g.release(0, 3);
    assert.equal(g.mark(), markBefore);
    assert.equal(seeks, seeksBefore);

    // !canSeek: bar drag must not commit.
    hit = 'bar'; frac = 0.1;
    g.press(0, 4); g.frame(); g.release(0, 5);
    assert.equal(g.mark(), markBefore);
    assert.equal(seeks, seeksBefore);

    // Press bar while seekable, flip mid-hold, release → still no commit.
    seekable = true;
    hit = 'bar'; frac = 0.9; current = 4800;
    g.press(0, 6);
    seekable = false;
    g.release(0, 7);
    assert.equal(g.mark(), markBefore);
    assert.equal(seeks, seeksBefore);

    // canSeek true: bar seek still works.
    seekable = true;
    hit = 'bar'; current = 4800; frac = 1200 / 7200;
    g.press(0, 8); g.release(0, 9);
    assert.equal(seeks, seeksBefore + 1);
    assert.equal(g.mark(), 4800);

    // Drag view / other buttons ignore canSeek.
    seekable = false;
    hit = null; angle = 0; view = { yaw: 0, tilt: 0 };
    g.press(0, 10); angle = 0.2; g.frame(); g.release(0, 11);
    assert.ok(Math.abs(view.yaw - 0.2) < 0.001);
    hit = 'play'; g.press(0, 12); g.release(0, 13);
    assert.equal(runs, 1);

    // No canSeek dep → treated as allowed (legacy).
    const g2 = createGestures({
        hitId: () => 'bar', dir: () => null, frac: () => 0.8,
        getView: () => ({ yaw: 0, tilt: 0 }), setView: () => {},
        getCurrent: () => 40, getDuration: () => 120, getKeys: () => [],
        seekTo: () => { seeks++; }, run: () => true, togglePlay: () => {},
    });
    const before = seeks;
    g2.press(0, 0); g2.release(0, 1);
    assert.equal(seeks, before + 1);
});

import { opensTrayOnPause } from '../vr/vr-source.js';
test('T2b-pause-opens-tray', () => {
    const infos = [{ kind: 'pad' }, { kind: 'tap' }], slots = [];
    let opened = 0;
    const g = createGestures({ hitId: () => null, dir: () => ({ x: 0, y: 0, z: -1 }),
        getView: () => ({ yaw: 0, tilt: 0 }), togglePlay: i => { slots.push(i); if (opensTrayOnPause(false, infos[i])) opened++; } });
    g.press(1, 0); g.release(1, 1); g.press(0, 2); g.release(0, 3);
    assert.deepEqual(slots, [1, 0]); assert.equal(opened, 1);
    assert.equal(opensTrayOnPause(undefined, infos[1]), false); assert.equal(opensTrayOnPause(true, infos[1]), false);
});
