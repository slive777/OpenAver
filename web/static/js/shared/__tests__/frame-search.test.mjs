import { test } from 'node:test';
import assert from 'node:assert/strict';
import { captureMidFrame, interpretImageSearch } from '../frame-search.js';

test('frame search maps precheck and decode failures to unreadable vs unsupported', async () => {
    for (const [status, kind] of [[404, 'unreadable'], [403, 'unsupported']]) {
        assert.equal((await captureMidFrame('/x', { fetch: async () => ({ status, ok: false }) })).kind, kind);
    }
    assert.equal((await captureMidFrame('/x', { fetch: async () => { throw Error(); } })).kind, 'unreadable');
    const immediateTimeout = (fn) => { queueMicrotask(fn); return 0; };
    assert.equal((await captureMidFrame('/x', { fetch: () => new Promise(() => {}), setTimeout: immediateTimeout })).kind, 'unreadable');
    for (const duration of [Infinity, NaN, 0]) {
        const video = { duration, videoWidth: 10, videoHeight: 10, removeAttribute() {}, load() {}, remove() {}, set src(v) { queueMicrotask(() => this.onloadedmetadata()); } };
        assert.equal((await captureMidFrame('/x', { fetch: async () => ({ status: 200, ok: true }), createVideo: () => video })).kind, 'unsupported');
    }
    const video = { duration: 10, videoWidth: 0, videoHeight: 10, removeAttribute() {}, load() {}, remove() {}, set src(v) { queueMicrotask(() => this.onloadedmetadata()); } };
    assert.equal((await captureMidFrame('/x', { fetch: async () => ({ status: 200, ok: true }), createVideo: () => video })).kind, 'unsupported');
    const stuck = { removeAttribute() {}, load() {}, remove() {} };
    assert.equal((await captureMidFrame('/x', { fetch: async () => ({ status: 200, ok: true }), createVideo: () => stuck, setTimeout: immediateTimeout })).kind, 'unsupported');
});

test('interpretImageSearch maps envelope to outcome', () => {
    assert.deepEqual(interpretImageSearch(429, { retry_after: 3 }), { kind: 'rate_limited', retry_after: 3 });
    assert.equal(interpretImageSearch(502, {}).kind, 'avscan_unreachable');
    assert.equal(interpretImageSearch(200, { candidates: [] }).kind, 'avscan_unreachable');
    assert.equal(interpretImageSearch(413, {}).kind, 'bad_image');
    assert.equal(interpretImageSearch(415, {}).kind, 'bad_image');
    assert.deepEqual(interpretImageSearch(200, { candidates: [{ searchable: false, code: 'raw' }] }), { kind: 'found_unsearchable', code: 'raw' });
    assert.deepEqual(interpretImageSearch(200, { candidates: [{ searchable: true, number: 'A' }], clear_hit: false, lead: 2 }), { kind: 'found', number: 'A', clearHit: false, lead: 2 });
});
