import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
if (typeof globalThis.window.t !== 'function') {
    globalThis.window.t = (k) => k;
}

register(
    new URL('../../pages/search/__tests__/alias-loader.mjs', import.meta.url),
    import.meta.url,
);

const { rescrapeState, stripNumPrefixes } = await import('../state-rescrape.js');

// ── 1. stripNumPrefixes 邊界條件 ──

test('stripNumPrefixes: bracket 形式 [ABC-123]片名 剝除前綴', () => {
    assert.equal(stripNumPrefixes('[ABC-123]片名', 'ABC-123'), '片名');
});


// ── 2. rescrapeCurrentTitleStripped 方法 ──


// ── 3. rescrapeShowPreserveTitle 五組案例 ──

test('rescrapeShowPreserveTitle: 目前標題與 preview 標題不同且番號未變時回傳 true', () => {
    const fakeThis = {
        ...rescrapeState(),
        rescrapeEntryPoint: 'lightbox',
        rescrapeNumber: 'ABC-123',
        _rescrapeVideo: { title: '[ABC-123]中文片名', number: 'ABC-123' },
        rescrapePreview: { title: '日文片名', number: 'ABC-123' },
    };
    assert.equal(fakeThis.rescrapeShowPreserveTitle(), true);
});

test('rescrapeShowPreserveTitle: 目前標題與新標題剝完前綴相同時回傳 false', () => {
    const fakeThis = {
        ...rescrapeState(),
        rescrapeEntryPoint: 'lightbox',
        rescrapeNumber: 'ABC-123',
        _rescrapeVideo: { title: '[ABC-123]片名', number: 'ABC-123' },
        rescrapePreview: { title: '片名', number: 'ABC-123' },
    };
    assert.equal(fakeThis.rescrapeShowPreserveTitle(), false);
});


// ── 4. rescrapeConfirm payload 三種情境 ──

test('rescrapeConfirm payload: preserve_title 恆為 false 當 rescrapeShowPreserveTitle 為 false', async () => {
    let sentBody = null;
    const origFetch = globalThis.fetch;
    globalThis.fetch = async (_url, opts) => {
        sentBody = JSON.parse(opts.body);
        return { json: async () => ({ success: true }) };
    };

    try {
        const fakeThis = {
            ...rescrapeState(),
            _rescraping: false,
            rescrapeCfWaiting: false,
            rescrapeEntryPoint: 'lightbox',
            rescrapeNumber: 'XYZ-999', // 番號已改，rescrapeShowPreserveTitle() 為 false
            _rescrapeVideo: { path: '/media/test.mp4', number: 'ABC-123', title: '[ABC-123]片名' },
            rescrapePreview: { title: '新片名', url: 'http://test' },
            rescrapePreserveTitle: true, // 殘留或預設 true
            refreshVideoData: async () => {},
            showToast: () => {},
            closeRescrape: () => {},
        };

        await rescrapeState().rescrapeConfirm.call(fakeThis);

        assert.ok(sentBody, 'fetch 應被呼叫');
        assert.equal(sentBody.preserve_title, false, '可見條件為 false 時 preserve_title 必須為 false');
    } finally {
        globalThis.fetch = origFetch;
    }
});


test('rescrapeConfirm payload: rescrapeShowPreserveTitle 為 true 且勾選時為 true', async () => {
    let sentBody = null;
    const origFetch = globalThis.fetch;
    globalThis.fetch = async (_url, opts) => {
        sentBody = JSON.parse(opts.body);
        return { json: async () => ({ success: true }) };
    };

    try {
        const fakeThis = {
            ...rescrapeState(),
            _rescraping: false,
            rescrapeCfWaiting: false,
            rescrapeEntryPoint: 'lightbox',
            rescrapeNumber: 'ABC-123',
            _rescrapeVideo: { path: '/media/test.mp4', number: 'ABC-123', title: '[ABC-123]中文片名' },
            rescrapePreview: { title: '日文片名', url: 'http://test' },
            rescrapePreserveTitle: true, // 勾選
            refreshVideoData: async () => {},
            showToast: () => {},
            closeRescrape: () => {},
        };

        await rescrapeState().rescrapeConfirm.call(fakeThis);

        assert.ok(sentBody, 'fetch 應被呼叫');
        assert.equal(sentBody.preserve_title, true);
    } finally {
        globalThis.fetch = origFetch;
    }
});

test('rescrapeConfirm：資料檔沒存成但封面換了 → 說失敗，也重讀這部片；什麼都沒寫就不重讀', async () => {
    const origFetch = globalThis.fetch;
    try {
        for (const switched of [false, true]) {          // switched＝送出後使用者已換開別部的視窗
            for (const cover_written of [true, false]) {
                const events = [];
                const video = { path: '/media/a.mp4', number: 'ABC-123', title: 'x' };
                const fakeThis = {
                    ...rescrapeState(),
                    rescrapeEntryPoint: 'lightbox',
                    rescrapeNumber: 'ABC-123',
                    _rescrapeVideo: video,
                    rescrapePreview: { title: '新片名' },
                    refreshVideoData: async (v) => events.push(['refresh', v.path]),
                    showToast: (message, kind) => events.push(['toast', message, kind]),
                    closeRescrape: () => events.push(['close']),
                };
                globalThis.fetch = async () => {
                    if (switched) fakeThis._rescrapeOpenGen = (fakeThis._rescrapeOpenGen || 0) + 1;
                    return { json: async () => ({ success: false, cover_written, error: '無法寫入：權限不足' }) };
                };

                await fakeThis.rescrapeConfirm();

                assert.deepEqual(events.filter((e) => e[0] === 'refresh'), cover_written ? [['refresh', video.path]] : []);
                assert.deepEqual(events.filter((e) => e[0] !== 'refresh'), [['toast', '無法寫入：權限不足', 'error']]);
            }
        }
    } finally {
        globalThis.fetch = origFetch;
    }
});

test('rescrapeConfirm：沒抓到封面就照實說，不說封面也覆蓋了', async () => {
    const origFetch = globalThis.fetch;
    try {
        for (const [cover_written, toast] of [
            [true, ['showcase.rescrape.success', 'success']],
            [false, ['showcase.rescrape.success_no_cover', 'warning']],
        ]) {
            const toasts = [];
            const fakeThis = {
                ...rescrapeState(),
                rescrapeEntryPoint: 'lightbox',
                rescrapeNumber: 'ABC-123',
                _rescrapeVideo: { path: '/media/a.mp4', number: 'ABC-123', title: 'x' },
                rescrapePreview: { title: '新片名' },
                refreshVideoData: async () => {},
                showToast: (message, kind) => toasts.push([message, kind]),
                closeRescrape: () => {},
            };
            globalThis.fetch = async () => ({ json: async () => ({ success: true, cover_written }) });

            await fakeThis.rescrapeConfirm();

            assert.deepEqual(toasts, [toast]);
        }
    } finally {
        globalThis.fetch = origFetch;
    }
});

// ── 5. openRescrape 狀態重設 ──


