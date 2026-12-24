import test from 'node:test';
import assert from 'node:assert/strict';
import { createFrameRate, RATE_WAIT_MS } from '../vr/vr-quality.js';

const session = (over = {}) => {
    const calls = [];
    const s = { calls, frameRate: 90, supportedFrameRates: new Float32Array([60, 72, 90]),
        updateTargetFrameRate(r) { calls.push(r); return Promise.resolve(); }, ...over };
    return s;
};

test('快速來回切：最後一次呼叫等於最後的片種，相同片種不重叫', () => {
    const s = session(), sync = createFrameRate(s, 60);
    for (const vr of [false, true, true, false, true, false, false]) sync(vr, 0);
    assert.deepEqual(s.calls, [60, 90, 60, 90]);
});

test('拒絕或丟例外：不往外丟、不每格重試', async () => {
    for (const fn of [() => Promise.reject(new TypeError('no')), () => { throw new Error('no'); }]) {
        let n = 0;
        const sync = createFrameRate(session({ updateTargetFrameRate() { n += 1; return fn(); } }), 60);
        for (let i = 0; i < 100; i++) sync(true, i);
        await Promise.resolve();
        assert.equal(n, 1);
    }
});

test('不支援 60 或瀏覽器沒有這個功能：完全不呼叫', () => {
    const q3 = session({ supportedFrameRates: new Float32Array([72, 90]) });
    createFrameRate(q3, 60)(true, 0);
    assert.deepEqual(q3.calls, []);
    for (const s of [{ frameRate: 90 }, session({ supportedFrameRates: undefined }), session({ updateTargetFrameRate: undefined })]) {
        createFrameRate(s, 60)(true, 0);
    }
    const off = session();
    createFrameRate(off, null)(true, 0);
    assert.deepEqual(off.calls, []);
    // 進場當下尚未填入清單（undefined 或空清單），稍後才填入 → 仍會切 60
    for (const initial of [undefined, new Float32Array([])]) {
        const lateList = session({ supportedFrameRates: initial });
        const sync = createFrameRate(lateList, 60);
        sync(true, 0);
        assert.deepEqual(lateList.calls, []);
        lateList.supportedFrameRates = new Float32Array([60, 72, 90]);
        sync(true, 16);
        assert.deepEqual(lateList.calls, [60]);
    }
});

test('原本的更新率：第一次要求切換前讀到的才算；一直讀不到才猜', () => {
    const T0 = 100000;
    const s = session({ frameRate: 0 }), sync = createFrameRate(s, 60);
    sync(true, T0); sync(true, T0 + RATE_WAIT_MS - 1);
    assert.deepEqual(s.calls, []);
    sync(true, T0 + RATE_WAIT_MS); sync(false, T0 + RATE_WAIT_MS + 1);
    assert.deepEqual(s.calls, [60, 90]);
    // 清單沒有 90：用最接近 90 的非目標值
    const no90 = session({ frameRate: 0, supportedFrameRates: new Float32Array([60, 72]) }), other = createFrameRate(no90, 60);
    other(true, 0); other(true, RATE_WAIT_MS); other(false, RATE_WAIT_MS + 1);
    assert.deepEqual(no90.calls, [60, 72]);
    // 先播一般片：要求前最後一個讀值才是原值；要求之後讀到的不算
    const late = session({ frameRate: 0 }), third = createFrameRate(late, 60);
    third(false, 0); third(false, RATE_WAIT_MS + 1);
    late.frameRate = 90; third(false, RATE_WAIT_MS + 500);
    late.frameRate = 72; third(false, RATE_WAIT_MS + 1000);
    assert.deepEqual(late.calls, []);
    third(true, 9000); late.frameRate = 60; third(true, 9100); third(false, 9200);
    assert.deepEqual(late.calls, [60, 72]);
});
