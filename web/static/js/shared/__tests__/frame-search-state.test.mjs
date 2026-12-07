import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mergeState } from '../merge-state.js';
import { frameSearchState } from '../state-frame-search.js';

globalThis.window = globalThis;
window.t = (key) => key;

test('frame search single flight, zero write on failure, stale generation dropped', async () => {
    let release;
    let captures = 0;
    const calls = [];
    const revoked = [];
    const deps = { capture: () => { captures++; return new Promise((r) => { release = r; }); }, fetch: async (url) => { calls.push(url); return { status: 200, json: async () => ({ candidates: [{ searchable: true, number: 'NEW' }], clear_hit: true }) }; }, url: { createObjectURL: () => 'blob:test', revokeObjectURL: (url) => revoked.push(url) } };
    const s = mergeState(frameSearchState(deps), { openRescrape: (...args) => calls.push(args), rescrapeWithSource: (source) => calls.push(source), showToast: (...args) => calls.push(args) });
    const first = s.frameSearchRun({ path: '/a', number: 'OLD' }, { origin: 'magnifier' });
    const second = s.frameSearchRun({ path: '/b' }, { origin: 'modal' });
    assert.equal(captures, 1);
    assert.equal(calls.length, 0);
    s.frameSearchOnClose();
    release({ kind: 'ok', blob: new Blob(['x']) });
    await Promise.all([first, second]);
    assert.equal(calls.length, 0);
    for (const origin of ['modal', 'magnifier']) {
        const p = s.frameSearchRun({ path: '/a', number: 'OLD' }, { origin });
        release({ kind: 'ok', blob: new Blob(['x']) });
        await p;
        assert.equal(s.rescrapeFrame.origin, origin);
        assert.equal(s.rescrapeNumber, 'NEW');
    }
    assert.equal(calls.filter(Array.isArray).length, 1);
    assert.equal(calls.filter((v) => v === 'auto').length, 2);
    s.frameSearchOnClose();
    assert.equal(revoked.length, 2);
    const p = s.frameSearchRun({ path: '/a' }, { origin: 'modal' });
    release({ kind: 'unreadable' });
    await p;
    assert.equal(calls.some((v) => typeof v === 'string' && (v.includes('enrich-single') || v.includes('overwrite_existing'))), false);
    const failures = [403, 404, 429, 502, 413, 415];
    for (const status of failures) {
        const requests = [];
        const failed = mergeState(frameSearchState({ capture: async () => ({ kind: 'ok', blob: new Blob(['x']) }), fetch: async (url) => { requests.push(url); return { status, json: async () => ({ retry_after: 3 }) }; }, url: deps.url }), { showToast: (...args) => requests.push(args), openRescrape: () => { throw Error('opened'); } });
        await failed.frameSearchRun({ path: '/a' }, { origin: 'modal' });
        assert.deepEqual(requests[0], '/api/image-search');
        assert.equal(requests.length, 2);
        assert.equal(failed.rescrapeFrame, null);
    }
});
