// TASK-209a-T3: shared 純函式底座（pick 述詞＋單寫入點同步）契約。
// 只用相對 import，不用 @/ alias。

import { test } from 'node:test';
import assert from 'node:assert/strict';

const { buildActressPillPredicate } = await import('../../../shared/actress-pill-filter.js');
const { syncActressFields } = await import('../../../shared/actress-sync.js');

function saveGlobals() {
    return {
        hadWindow: Object.prototype.hasOwnProperty.call(globalThis, 'window'),
        windowVal: globalThis.window,
        hadAlpine: Object.prototype.hasOwnProperty.call(globalThis, 'Alpine'),
        alpineVal: globalThis.Alpine,
    };
}

function restoreGlobals(s) {
    if (s.hadWindow) globalThis.window = s.windowVal;
    else delete globalThis.window;
    if (s.hadAlpine) globalThis.Alpine = s.alpineVal;
    else delete globalThis.Alpine;
}

test('[T3-pick-matrix] 精選 ≥/=/≤ × 金銀銅＋未精選永不命中，與 age 疊加取交集', () => {
    const s = saveGlobals();
    try {
        globalThis.window = globalThis;
        const list = [
            { name: 'gold', user_rating: 3, age: 30 },
            { name: 'silver', user_rating: 2, age: 30 },
            { name: 'bronze', user_rating: 1, age: 30 },
            { name: 'zero', user_rating: 0, age: 30 },
            { name: 'missing', age: 30 },
            { name: 'goldOld', user_rating: 3, age: 40 },
        ];
        const names = (pills) => list.filter(buildActressPillPredicate(pills)).map((a) => a.name);
        assert.deepEqual(names([{ dim: 'pick', value: '1' }]), ['gold', 'silver', 'bronze', 'goldOld']);
        assert.deepEqual(names([{ dim: 'pick', value: '2', op: '>=' }]), ['gold', 'silver', 'goldOld']);
        assert.deepEqual(names([{ dim: 'pick', value: '2', op: '=' }]), ['silver']);
        assert.deepEqual(names([{ dim: 'pick', value: '2', op: '<=' }]), ['silver', 'bronze']);
        assert.deepEqual(names([{ dim: 'pick', value: '3', op: '=' }]), ['gold', 'goldOld']);
        assert.deepEqual(names([{ dim: 'pick', value: '9' }]), []);
        assert.deepEqual(names([{ dim: 'pick', value: '0' }]), []);
        assert.deepEqual(names([{ dim: 'pick', value: '2', op: '~' }]), []);
        assert.deepEqual(names([{ dim: 'pick', value: 2, op: '>=' }]), []);
        assert.deepEqual(
            names([{ dim: 'pick', value: '2', op: '>=' }, { dim: 'age', op: '=', value: '30' }]),
            ['gold', 'silver'],
        );
    } finally {
        restoreGlobals(s);
    }
});

test('[T3-proxy-once] 共享底層只經最高優先 Proxy 寫一次，不先寫 raw', () => {
    const s = saveGlobals();
    try {
        globalThis.window = globalThis;
        let rawWrites = 0;
        let proxySets = 0;
        let backing;
        const bottom = { name: 'A' };
        Object.defineProperty(bottom, 'user_rating', {
            get() { return backing; },
            set(v) { rawWrites++; backing = v; },
            enumerable: true,
            configurable: true,
        });
        const proxyToRaw = new WeakMap();
        const proxy = new Proxy(bottom, {
            set(t, p, v, r) { proxySets++; return Reflect.set(t, p, v, r); },
        });
        proxyToRaw.set(proxy, bottom);
        globalThis.window.Alpine = { raw(o) { return proxyToRaw.get(o) || o; } };
        globalThis.Alpine = globalThis.window.Alpine;
        const paginated = [{ name: 'Other', user_rating: 0 }];
        const all = [bottom];
        syncActressFields(paginated, 'A', { user_rating: 3 }, { currentLightboxActress: proxy, allActresses: all });
        assert.equal(rawWrites, 1);
        assert.equal(proxySets, 1);
        assert.equal(backing, 3);
        assert.equal(paginated[0].user_rating, 0);
    } finally {
        restoreGlobals(s);
    }
});

test('[T3-decoupled-copy] 脫鉤副本與牆格兩者皆更新，user_rating:0 合法寫入', () => {
    const s = saveGlobals();
    try {
        globalThis.window = globalThis;
        globalThis.window.Alpine = {};
        globalThis.Alpine = globalThis.window.Alpine;
        const paginated = [{ name: 'A', photo_url: 'old-wall', user_rating: 2 }];
        const lightbox = { name: 'A', photo_url: 'old-lb', user_rating: 2 };
        syncActressFields(paginated, 'A', { photo_url: '/new-url', user_rating: 0 }, { currentLightboxActress: lightbox });
        assert.equal(paginated[0].photo_url, '/new-url');
        assert.equal(lightbox.photo_url, '/new-url');
        assert.equal(paginated[0].user_rating, 0);
        assert.equal(lightbox.user_rating, 0);
        assert.equal(paginated[0].avatar_url, '');
        assert.equal(lightbox.avatar_url, '');
    } finally {
        restoreGlobals(s);
    }
});

test('[T3-cross-page] paginated 未命中改寫總表，四處皆無時靜默不拋錯', () => {
    const s = saveGlobals();
    try {
        globalThis.window = globalThis;
        globalThis.window.Alpine = {};
        globalThis.Alpine = globalThis.window.Alpine;
        const paginated = [{ name: 'Other', user_rating: 0 }];
        const all = [{ name: 'A', user_rating: 1 }];
        syncActressFields(paginated, 'A', { user_rating: 3 }, { allActresses: all });
        assert.equal(all[0].user_rating, 3);
        assert.equal(paginated[0].user_rating, 0);
        assert.doesNotThrow(() => {
            syncActressFields([{ name: 'X' }], 'Ghost', { user_rating: 3 }, { allActresses: [{ name: 'Y' }] });
        });
    } finally {
        restoreGlobals(s);
    }
});

test('[T3-thumb-url] 換照跟著換縮圖戳記或降級，falsy 不新增 key，avatar 照清', () => {
    const s = saveGlobals();
    try {
        globalThis.window = globalThis;
        globalThis.window.Alpine = {};
        globalThis.Alpine = globalThis.window.Alpine;
        const a = { name: 'A', photo_url: '/old', photo_thumb_url: '/old-thumb', avatar_url: '/old-avatar', _photoError: true, _photoLoaded: true };
        syncActressFields([a], 'A', { photo_url: '/api/actresses/photo/A?v=xyz' });
        assert.equal(a.photo_thumb_url, '/api/actresses/thumb/A?v=xyz');
        assert.equal(a.avatar_url, '');
        assert.equal(a._photoError, false);
        assert.equal(a._photoLoaded, false);
        const b = { name: 'B', photo_url: '/old', photo_thumb_url: '/old-thumb', avatar_url: 'x' };
        syncActressFields([b], 'B', { photo_url: 'https://example.com/new.jpg' });
        assert.equal(b.photo_thumb_url, null);
        assert.equal(b.avatar_url, '');
        const c = { name: 'C', photo_url: '/old' };
        syncActressFields([c], 'C', { photo_url: '/api/actresses/photo/C?v=qq' });
        assert.equal('photo_thumb_url' in c, false);
        assert.equal(c.avatar_url, '');
        assert.equal('user_rating' in c, false);
    } finally {
        restoreGlobals(s);
    }
});
