// TASK-233e-T5: Android 返回手勢（CloseWatcher）單元測試
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, removeItem() {} };
register(new URL('../../pages/search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const { stateLightbox } = await import('../../pages/showcase/state-lightbox.js');
const { installBackClose } = await import('@/shared/back-close.js');

function makeEnv({ hasWatcher = true, coarse = true } = {}) {
    const watchers = [], cap = [], bub = [], timers = [];
    class FakeWatcher {
        constructor() { this.active = true; this.onclose = null; watchers.push(this); }
        destroy() { this.active = false; }
        requestClose() { if (!this.active) return; this.active = false; this.onclose?.(); }
    }
    const env = {
        CloseWatcher: hasWatcher ? FakeWatcher : undefined,
        matchMedia: (q) => ({ matches: coarse && q === '(pointer: coarse)' }),
        document: { body: { tagName: 'BODY' } },
        addEventListener(type, fn, opts) {
            if (type === 'keydown') (opts === true || opts?.capture ? cap : bub).push(fn);
        },
        setTimeout(fn) { timers.push(fn); return timers.length; },
    };
    const live = () => watchers.filter((w) => w.active);
    return {
        env,
        listenerCount: () => cap.length + bub.length,
        createdCount: () => watchers.length,
        liveCount: () => live().length,
        pressBack: () => live().at(-1)?.requestClose(),
        flush: () => { while (timers.length) timers.shift()(); },
        pressEsc(target, onTarget) {
            let stopped = false;
            const ev = { key: 'Escape', target, preventDefault() {}, stopPropagation() { stopped = true; } };
            for (const fn of cap) fn(ev);
            if (onTarget) onTarget(ev);
            if (!stopped) for (const fn of bub) fn(ev);
            live().at(-1)?.requestClose();
        },
    };
}

function makeHost(init = {}) {
    const lbx = stateLightbox();
    return {
        lightboxOpen: false, lbxPop: null, addingLbTag: false, ...init,
        handleKeydown: lbx.handleKeydown,
        lbxPopClose() { this.lbxPop = null; },
        cancelAddLbTag() { this.addingLbTag = false; },
        closeLightbox() { this.lightboxOpen = false; },
    };
}

test('backclose_one_layer_per_back', () => {
    const rig = makeEnv();
    const host = makeHost({ lightboxOpen: true, lbxPop: 'title', addingLbTag: true });
    const sync = installBackClose(host, rig.env);
    sync();
    assert.equal(rig.liveCount(), 1);
    rig.pressBack();
    assert.deepEqual([host.lbxPop, host.addingLbTag, host.lightboxOpen, rig.liveCount()], [null, true, true, 1]);
    rig.pressBack();
    assert.deepEqual([host.lbxPop, host.addingLbTag, host.lightboxOpen, rig.liveCount()], [null, false, true, 1]);
    rig.pressBack();
    assert.deepEqual([host.lightboxOpen, rig.liveCount()], [false, 0]);
    host.lightboxOpen = true;
    sync();
    assert.equal(rig.liveCount(), 1);
    host.lightboxOpen = false;
    sync();
    assert.equal(rig.liveCount(), 0);
});

test('backclose_zero_outside_touch', () => {
    for (const opts of [{ hasWatcher: false, coarse: true }, { hasWatcher: true, coarse: false }]) {
        const rig = makeEnv(opts);
        const host = makeHost({ lightboxOpen: true });
        const sync = installBackClose(host, rig.env);
        assert.doesNotThrow(() => sync());
        assert.equal(rig.createdCount(), 0);
        assert.equal(rig.listenerCount(), 0);
    }
});

test('backclose_esc_no_second_layer', () => {
    const rig = makeEnv();
    const host = makeHost({ lightboxOpen: true, addingLbTag: true });
    const sync = installBackClose(host, rig.env);
    sync();
    rig.pressEsc({ tagName: 'INPUT' }, (ev) => { host.cancelAddLbTag(); ev.stopPropagation(); });
    assert.deepEqual([host.addingLbTag, host.lightboxOpen, rig.liveCount()], [false, true, 0]);
    rig.flush();
    assert.equal(rig.liveCount(), 1);
    rig.pressBack();
    assert.deepEqual([host.lightboxOpen, rig.liveCount()], [false, 0]);
});
