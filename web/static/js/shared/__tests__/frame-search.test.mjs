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
    for (const mode of ['loadeddata', 'canplay', 'ready']) {
        let draws = 0;
        const fake = { duration: 10, videoWidth: 10, videoHeight: 10, readyState: ['loadeddata', 'canplay'].includes(mode) ? 1 : 2, removeAttribute() {}, load() {}, remove() {} };
        fake.requestVideoFrameCallback = () => { throw new Error('frame callback must not be used'); };
        const pending = captureMidFrame('/x', {
            fetch: async () => ({ status: 200, ok: true }),
            createVideo: () => fake,
            createCanvas: () => ({ getContext: () => ({ drawImage: () => { draws++; } }), toBlob: (callback) => callback(new Blob(['image'])) }),
        });
        await new Promise((resolve) => setImmediate(resolve));
        fake.onloadedmetadata();
        fake.onseeked();
        if (mode === 'loadeddata' || mode === 'canplay') {
            assert.equal(draws, 0, 'must wait for loadeddata or canplay before drawing');
            fake.readyState = 2;
            fake['on' + mode]();
        } else {
            assert.equal(draws, 1, 'ready video draws immediately');
        }
        assert.equal((await pending).kind, 'ok');
        assert.equal(draws, 1);
        assert.equal(fake.onloadeddata, null);
        assert.equal(fake.oncanplay, null);
    }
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
