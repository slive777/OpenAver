/** state-lbx-stills.js（TASK-222-T3a）mutation 閘：active is false after the key… */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { lbxStillsState } from '../state-lbx-stills.js';

function makeHarness({
    key = 'path/a', open = true, urls = ['u0', 'u1', 'u2', 'u3', 'u4'],
    coverUrl = 'cover.jpg', gateOk = true, withMotion = true, coverAr,
} = {}) {
    let curKey = key, curOpen = open, curUrls = urls.slice(), curGate = gateOk;
    const rootEl = { tag: 'lightbox-content' };
    const legacyCalls = [];
    const motionCalls = { enter: [], exit: [], step: [], kill: [], resize: [] };
    const closed = { addTag: 0, pop: 0 };
    const prevGCS = globalThis.getComputedStyle;
    globalThis.getComputedStyle = () => ({
        getPropertyValue(n) { return n === '--lbx-stills-ok' && curGate ? '1' : ''; },
    });
    /** @type {any} */
    let s;
    const deps = {
        key: (c) => { assert.equal(c, s); return curKey; },
        isOpen: (c) => { assert.equal(c, s); return curOpen; },
        urls: (c) => { assert.equal(c, s); return curUrls; },
        coverUrl: (c) => { assert.equal(c, s); return coverUrl; },
        root: (c) => { assert.equal(c, s); return rootEl; },
        legacyOpen: (c, u) => { assert.equal(c, s); legacyCalls.push(u.slice()); },
    };
    if (withMotion) {
        deps.motion = {
            enter(root, args) {
                motionCalls.enter.push({ root, args, activeAtCall: s.lbxStillsActive() });
            },
            exit(root, args) { motionCalls.exit.push({ root, args }); },
            step(root, args) { motionCalls.step.push({ root, args }); },
            kill(root) { motionCalls.kill.push({ root }); },
            resize(root, args) { motionCalls.resize.push({ root, args }); },
        };
    }
    if (coverAr !== undefined) deps.coverAr = () => coverAr;
    s = Object.assign({
        addingLbTag: true,
        lbxPop: { open: true },
        cancelAddLbTag() { closed.addTag++; this.addingLbTag = false; },
        lbxPopClose() { closed.pop++; this.lbxPop = null; },
    }, lbxStillsState(deps));
    return {
        s, rootEl, legacyCalls, motionCalls, closed,
        setKey(v) { curKey = v; },
        setOpen(v) { curOpen = v; },
        setUrls(v) { curUrls = v.slice(); },
        setGate(v) { curGate = v; },
        restore() { globalThis.getComputedStyle = prevGCS; },
    };
}

test('active is false after the key changes and stays false when it changes back', () => {
    const h = makeHarness();
    const { s } = h;
    try {
        s.lbxStillsEnter();
        assert.equal(s.lbxStillsActive(), true);
        s.lbxStillsSync();
        assert.equal(s.lbxStillsActive(), true);
        assert.equal(h.closed.addTag, 1);
        assert.equal(h.closed.pop, 1);
        assert.equal(s.addingLbTag, false);
        assert.equal(s.lbxPop, null);
        assert.equal(h.motionCalls.enter.length, 1);
        assert.equal(h.motionCalls.enter[0].activeAtCall, true);

        h.setKey('path/b');
        assert.equal(s.lbxStillsOn, true, 'On still true before Sync');
        assert.equal(s.lbxStillsActive(), false, 'Active must check key before Sync');
        s.lbxStillsSync();
        assert.equal(s.lbxStillsOn, false);
        h.setKey('path/a');
        s.lbxStillsSync();
        assert.equal(s.lbxStillsActive(), false, 'changing key back must not revive');

        s.lbxStillsEnter();
        h.setOpen(false);
        s.lbxStillsSync();
        assert.equal(s.lbxStillsActive(), false);

        h.setOpen(true);
        s.lbxStillsEnter();
        s.lbxStillsJump(2);
        assert.equal(s.lbxStillsIdx, 2);
        s.lbxStillsOnDataChange();
        assert.equal(s.lbxStillsActive(), true);
        assert.equal(s.lbxStillsIdx, 2);
        h.setUrls(['x0', 'x1']);
        s.lbxStillsOnDataChange();
        assert.equal(s.lbxStillsOn, false);

        h.setUrls(['u0', 'u1', 'u2', 'u3', 'u4']);
        s.lbxStillsEnter();
        const killBefore = h.motionCalls.kill.length;
        s.lbxStillsReset();
        assert.equal(h.motionCalls.kill.length, killBefore + 1);

        s.lbxStillsEnter();
        const stepBefore = h.motionCalls.step.length;
        for (let i = 0; i < 10; i++) s.lbxStillsNext();
        assert.equal(s.lbxStillsIdx, 4);
        assert.equal(h.motionCalls.step.length, stepBefore + 4);
        s.lbxStillsNext();
        assert.equal(h.motionCalls.step.length, stepBefore + 4, 'Next at end must not call step');
    } finally {
        h.restore();
    }
});

test('toggle outside gate opens legacy and leaves stills off', () => {
    const h = makeHarness({ gateOk: false });
    const { s } = h;
    try {
        s.lbxStillsToggle();
        assert.equal(h.legacyCalls.length, 1, 'legacyOpen once');
        assert.deepEqual(h.legacyCalls[0], ['u0', 'u1', 'u2', 'u3', 'u4']);
        assert.equal(s.lbxStillsOn, false);
        assert.equal(s.lbxStillsKey, '');
        assert.equal(s.lbxStillsSig, '');
        assert.equal(h.motionCalls.enter.length, 0);

        h.setGate(true);
        s.lbxStillsToggle();
        assert.equal(s.lbxStillsActive(), true);
        s.lbxStillsToggle();
        assert.equal(s.lbxStillsOn, false);
        assert.equal(h.motionCalls.exit.length, 1);

        const h2 = makeHarness({ withMotion: false, gateOk: true });
        try {
            h2.s.lbxStillsEnter();
            assert.equal(h2.s.lbxStillsActive(), true);
            h2.s.lbxStillsNext();
            h2.s.lbxStillsReset();
            assert.equal(h2.s.lbxStillsOn, false);
        } finally {
            h2.restore();
        }
    } finally {
        h.restore();
    }
});
