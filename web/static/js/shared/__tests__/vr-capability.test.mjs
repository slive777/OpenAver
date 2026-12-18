// TASK-223-T5a：detectVrSupport 純函式邊界表。
import { test } from 'node:test';
import assert from 'node:assert/strict';
const { detectVrSupport } = await import('../vr/vr-capability.js');
const mk = (r, n = { c: 0 }) => ({ n, o: { async isSessionSupported(m) { n.c++; assert.equal(m, 'immersive-vr'); return typeof r === 'function' ? r() : r; } } });
test('T5a-unsupported-false：http／非安全／xr 缺／支援 false／reject 皆 false，且 http 不問 xr', async () => {
    const h = mk(true);
    assert.equal(await detectVrSupport({ location: { protocol: 'http:' }, xr: h.o, isSecure: true }), false);
    assert.equal(h.n.c, 0, 'http must not ask xr');
    for (const [a, e] of [
        [{ location: { protocol: 'https:' }, xr: mk(true).o, isSecure: false }, false],
        [{ location: { protocol: 'https:' }, xr: undefined, isSecure: true }, false],
        [{ location: { protocol: 'https:' }, xr: null, isSecure: true }, false],
        [{ location: { protocol: 'https:' }, xr: mk(false).o, isSecure: true }, false],
        [{ location: { protocol: 'https:' }, xr: mk(() => Promise.reject(new Error('x'))).o, isSecure: true }, false],
        [{ location: { protocol: 'https:' }, xr: mk('yes').o, isSecure: true }, false],
    ]) assert.equal(await detectVrSupport(a), e);
});
test('T5a-supported-true：https ∧ isSecure ∧ 支援 → true', async () => {
    assert.equal(await detectVrSupport({ location: { protocol: 'https:' }, xr: mk(true).o, isSecure: true }), true);
});
