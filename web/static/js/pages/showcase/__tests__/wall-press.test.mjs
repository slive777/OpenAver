// TASK-233b-T6：手指長按進多選行為測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { _setVideosReady } = await import('../state-base.js');
const { stateWallSelect } = await import('../state-wall-select.js');
const { stateWallMenu } = await import('../state-wall-menu.js');

const A = 'file:///C:/a.mp4';
const B = 'file:///C:/b.mp4';

function withEnv(fn) {
    const prevWindow = globalThis.window;
    const prevGetSel = prevWindow?.getSelection;
    let cleared = 0;
    globalThis.window = globalThis;
    globalThis.window.getSelection = () => ({ removeAllRanges() { cleared++; } });
    _setVideosReady(true);
    try {
        fn(() => cleared);
    } finally {
        _setVideosReady(false);
        if (prevWindow === undefined) delete globalThis.window;
        else {
            globalThis.window = prevWindow;
            if (prevGetSel === undefined) delete globalThis.window.getSelection;
            else globalThis.window.getSelection = prevGetSel;
        }
    }
}

function makeTarget(path, inInfo = false) {
    const card = path ? { getAttribute: (n) => (n === 'data-wall-path' ? path : null) } : null;
    return {
        closest(sel) {
            if (sel === '[data-wall-path]') return card;
            if (inInfo && (sel === '.card-info' || sel === 'button, a, .card-info')) return this;
            return null;
        },
    };
}

function makeEv({ path = A, id = 1, type = 'touch', primary = true, button = 0, x = 100, y = 100, inInfo = false } = {}) {
    return {
        pointerId: id,
        pointerType: type,
        isPrimary: primary,
        button,
        clientX: x,
        clientY: y,
        shiftKey: false,
        target: makeTarget(path, inInfo),
        defaultPrevented: false,
        stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
    };
}

function makeComp() {
    return Object.assign({}, stateWallSelect(), stateWallMenu(), {
        search: '',
        _appliedSearch: '',
        _heroCardReconcilePending: false,
        showFavoriteActresses: false,
        paginatedVideos: [{ path: A }, { path: B }],
    });
}

function dispatchClick(c, ev) {
    c.wallMenuClickCapture(ev);
    if (!ev.stopped) c.wallSelectClickCapture(ev);
}

test('wallpress_move_or_second_finger_cancels', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    withEnv((getCleared) => {
        const c = makeComp();
        c.wallMenuPointerDown(makeEv());
        t.mock.timers.tick(499);
        assert.equal(c.msActive, false);
        t.mock.timers.tick(1);
        assert.equal(c.msActive, true);
        assert.equal(c.msMarks[A], true);
        assert.equal(getCleared(), 1);

        const jitter = makeComp();
        jitter.wallMenuPointerDown(makeEv({ x: 100, y: 100 }));
        jitter.wallPressMove(makeEv({ x: 106, y: 100 }));
        t.mock.timers.tick(500);
        assert.equal(jitter.msActive, true);

        const moved = makeComp();
        moved.wallMenuPointerDown(makeEv({ x: 100, y: 100 }));
        moved.wallPressMove(makeEv({ x: 111, y: 100 }));
        t.mock.timers.tick(500);
        assert.equal(moved.msActive, false);

        const pinch = makeComp();
        pinch.wallMenuPointerDown(makeEv({ id: 1, path: A }));
        pinch.wallMenuPointerDown(makeEv({ id: 2, primary: false, path: B }));
        t.mock.timers.tick(1000);
        assert.equal(pinch.msActive, false);

        const info = makeComp();
        const ctx = makeEv({ inInfo: true });
        info.wallMenuContextMenu(ctx);
        assert.equal(ctx.defaultPrevented, false);
        assert.equal(info.msCount, 0);
    });
});

test('wallpress_release_click_keeps_mark', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    withEnv(() => {
        const c1 = makeComp();
        c1.wallMenuPointerDown(makeEv());
        t.mock.timers.tick(500);
        assert.equal(c1.msActive, true);
        assert.equal(c1.msCount, 1);
        c1.wallPressEnd(makeEv());
        const click1 = makeEv();
        dispatchClick(c1, click1);
        assert.equal(click1.stopped, true);
        assert.equal(c1.msActive, true);
        assert.equal(c1.msCount, 1);
        assert.equal(c1.msMarks[A], true);

        const c2 = makeComp();
        c2.wallMenuPointerDown(makeEv());
        const ctx = makeEv();
        c2.wallMenuContextMenu(ctx);
        assert.equal(ctx.defaultPrevented, true);
        assert.equal(c2.msActive, true);
        assert.equal(c2.msCount, 1);
        t.mock.timers.tick(500);
        assert.equal(c2.msCount, 1);
        c2.wallPressEnd(makeEv());
        const click2 = makeEv();
        dispatchClick(c2, click2);
        assert.equal(click2.stopped, true);
        assert.equal(c2.msActive, true);
        assert.equal(c2.msCount, 1);
        assert.equal(c2.msMarks[A], true);
    });
});

test('wallpress_eat_flag_does_not_linger', (t) => {
    t.mock.timers.enable({ apis: ['setTimeout'] });
    withEnv(() => {
        const c = makeComp();
        c.wallMenuPointerDown(makeEv({ path: A }));
        t.mock.timers.tick(500);
        assert.equal(c.msActive, true);
        assert.equal(c.msCount, 1);
        c.wallPressEnd(makeEv({ path: A }));

        const downB = makeEv({ path: B });
        c.wallMenuPointerDown(downB);
        c.wallPressEnd(downB);
        dispatchClick(c, makeEv({ path: B }));
        assert.equal(c.msCount, 2);
        assert.equal(c.msMarks[A], true);
        assert.equal(c.msMarks[B], true);
    });
});
