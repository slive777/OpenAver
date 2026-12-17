/** lbx-stills.js（TASK-222-T3a）mutation 閘：latest request wins…／step clamps… */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clampIdx, stepIdx, createStillsLoader } from '../lbx-stills.js';

function deferred() {
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    return { promise, resolve };
}
const flush = () => new Promise((r) => setImmediate(r));

test('latest request wins when results settle out of order', async () => {
    const mounts = [];
    const pending = new Map();
    const loader = createStillsLoader({
        load(src) {
            const d = deferred();
            pending.set(src, d);
            return d.promise;
        },
        mount(spec) { mounts.push(spec); },
    });

    loader.request('A', 1);
    loader.request('B', 1);
    loader.request('C', 1);
    pending.get('B').resolve({ ok: true, node: 'nB' });
    await flush();
    pending.get('A').resolve({ ok: true, node: 'nA' });
    await flush();
    pending.get('C').resolve({ ok: true, node: 'nC' });
    await flush();
    assert.equal(mounts.length, 1, 'only the latest request mounts');
    assert.equal(mounts[0].src, 'C');
    assert.equal(mounts[0].ok, true);
    assert.equal(mounts[0].node, 'nC');

    const beforeReset = mounts.length;
    loader.request('D', 1);
    loader.reset();
    pending.get('D').resolve({ ok: true, node: 'nD' });
    await flush();
    assert.equal(mounts.length, beforeReset, 'reset drops late result');

    const failAt = mounts.length;
    loader.request('E', 1);
    pending.get('E').resolve({ ok: false });
    await flush();
    assert.equal(mounts.length, failAt + 1);
    assert.equal(mounts[failAt].ok, false, 'failed latest mounts 讀不到 spec');
    assert.equal(mounts[failAt].src, 'E');

    loader.request('F', 1);
    pending.get('F').resolve({ ok: true, node: 'nF' });
    await flush();
    assert.equal(mounts.length, failAt + 2);
    assert.equal(mounts[failAt + 1].ok, true);
    assert.equal(mounts[failAt + 1].src, 'F');
    assert.equal(mounts[failAt + 1].node, 'nF');
});

test('step clamps at the end and never wraps', () => {
    assert.equal(clampIdx(-1, 5), 0);
    assert.equal(clampIdx(99, 5), 4);
    let idx = 0;
    for (let i = 0; i < 10; i++) idx = stepIdx(idx, 1, 5);
    assert.equal(idx, 4, 'n=5 Next×10 stays at last');
    assert.equal(stepIdx(0, -1, 5), 0, 'Prev at start stays');
    assert.equal(stepIdx(stepIdx(4, 1, 5), 1, 5), 4, 'never wraps to 0');
});
