import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createActions } from '../vr/vr-actions.js';
import { layoutTray } from '../vr/vr-tray-layout.js';

test('T7-actions-contract', () => {
    const calls = [];
    const deps = Object.fromEntries(['zoomReset', 'exit', 'recenter', 'toggleSwap', 'cycleCurve', 'toggleProjection', 'gotoPart', 'pick'].map(k => [k, (...args) => calls.push([k, ...args])]));
    const actions = createActions(deps);
    const expected = { zoom: ['zoomReset'], center: ['recenter'], swap: ['toggleSwap'], curve: ['cycleCurve'], proj180: ['toggleProjection'], exit: ['exit'], star: ['pick'] };
    for (const [vr, partCount] of [[true, 3], [false, 1]]) {
        const layout = layoutTray({
            vr, partCount, labels: {},
            features: { star: true, stills: false, similar: false },
            measureText: (s, px) => s.length * px * 0.6,
        });
        for (const { id } of layout.buttons) {
            calls.length = 0;
            assert.equal(actions.run(id, 123), true, id);
            assert.deepEqual(calls, [id.startsWith('part:') ? ['gotoPart', Number(id.slice(5))] : expected[id]]);
        }
    }
    calls.length = 0;
    assert.equal(actions.run('zoom', 123), true);
    assert.deepEqual(calls, [['zoomReset']]);
    for (const id of ['bar', 'mark', 'foo']) { calls.length = 0; assert.equal(actions.run(id, 123), false); assert.deepEqual(calls, []); }
});
