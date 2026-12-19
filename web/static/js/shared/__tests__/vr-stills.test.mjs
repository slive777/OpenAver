// TASK-224b-T11：劇照牆入口（張數／鈕條件／開關與取消在飛）
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createStills } from '../vr/vr-stills.js';

function stills(n) {
    return Array.from({ length: n }, (_, i) => `still://${i}`);
}

function harness(init = {}) {
    let work = Object.hasOwn(init, 'work') ? init.work : { stills: stills(25) };
    let openKind = init.openKind ?? null;
    const opens = [];
    const closes = [];
    const cancels = [];
    const anchor = { head: { x: 1, y: 2, z: 3 }, yaw: 0.5, pitch: -0.1 };
    const api = createStills({
        getWork: () => work,
        openWall: (name, opts) => { opens.push({ name, opts }); openKind = name; },
        closeWall: () => { closes.push(1); openKind = null; },
        openKind: () => openKind,
        cancelSimilar: () => { cancels.push(1); },
        getAnchor: () => anchor,
        ...init.deps,
    });
    return {
        api, opens, closes, cancels, anchor,
        set work(v) { work = v; },
        get work() { return work; },
        set openKind(v) { openKind = v; },
        get openKind() { return openKind; },
    };
}

test('T11-S1 cap 18 keeps order; under 6 pass through', () => {
    const h = harness();
    assert.equal(h.api.available(), true);
    h.api.toggle();
    assert.equal(h.opens.length, 1);
    const { name, opts } = h.opens[0];
    assert.equal(name, 'stills');
    assert.equal(opts.items.length, 18);
    assert.deepEqual(opts.items, stills(25).slice(0, 18));
    assert.equal(opts.anchor, h.anchor);
    assert.equal(opts.kind, undefined);
    assert.equal(opts.starColors, undefined);

    const h4 = harness({ work: { stills: stills(4) } });
    h4.api.toggle();
    assert.equal(h4.opens.length, 1);
    assert.deepEqual(h4.opens[0].opts.items, stills(4));
});

test('T11-S2 available empty/missing; no cache; cancelSimilar before open', () => {
    for (const bad of [[], undefined, null, { stills: undefined }, {}]) {
        const work = bad && typeof bad === 'object' && !Array.isArray(bad) ? bad : { stills: bad };
        const h = harness({ work });
        assert.equal(h.api.available(), false, JSON.stringify(bad));
        h.api.toggle();
        assert.equal(h.opens.length, 0, JSON.stringify(bad));
    }

    const h = harness({ work: { stills: [] } });
    assert.equal(h.api.available(), false);
    h.work = { stills: stills(3) };
    assert.equal(h.api.available(), true);

    h.openKind = 'similar';
    h.api.toggle();
    assert.equal(h.cancels.length, 1);
    assert.equal(h.opens.length, 1);
    assert.equal(h.opens[0].name, 'stills');

    const h2 = harness();
    h2.api.toggle();
    assert.equal(h2.cancels.length, 1);
    assert.equal(h2.opens.length, 1);
});

test('T11-S3 toggle closes when open; reopens when closed', () => {
    const h = harness();
    h.api.toggle();
    assert.equal(h.opens.length, 1);
    assert.equal(h.closes.length, 0);

    h.openKind = 'stills';
    h.api.toggle();
    assert.equal(h.closes.length, 1);
    assert.equal(h.opens.length, 1);

    h.openKind = null;
    h.api.toggle();
    assert.equal(h.opens.length, 2);
    assert.equal(h.closes.length, 1);
});
