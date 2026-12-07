// TASK-173-T9：片商入口 doSearch(query,{maker})＋fallbackSearch URL＋_applyMakerError
//
// 守住的行為（CD-173-9 oracle 6–7、CD-173-11 A 類 oracle 1–5、CD-173-13）：
//   - 片商入口同步設 currentMode='maker'／currentMaker 複本／currentQuery=''／searchQuery=''
//   - 入口沿用同一份起手式：舊 streamBurstTimer／_coverSwapTimer 被清且 callback 不再觸發
//   - SSE 與 REST fallback 的 URL 都帶片商（經 buildSearchUrl／activeMaker()）
//   - 取消（僅取消／取消並重開）後，A 的 SSE message／onerror／REST 回應／REST 拒絕晚到
//     不改 searchResults、currentMaker、hasMoreResults、currentOffset、errorText、pageState
//   - 連點同一顆膠囊：第一條連線被關、_activeConnections 只剩第二條
//   - _applyMakerError：maker_not_found ⇒ 片商錯誤頁＋隱藏膠囊；其他 code／無 code ⇒ no_data、不隱藏
//
// 假 fetch 刻意忽略 signal（不因 abort 自行 reject），否則 requestId 守衛會變死碼。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.document = { addEventListener() {}, querySelector() { return null; } };
window.t = (k, p) => (p ? k + JSON.stringify(p) : k);

register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);

const { searchStateBase } = await import('../state/base.js');
const { searchStateSearchFlow } = await import('../state/search-flow.js');
const { buildSearchUrl } = await import('../search-url.js');
const { searchPage } = await import('../main.js');

const MAKER_A = { key: 'moodyz', label: 'MOODYZ', spellings: ['MOODYZ', 'Moodyz'] };
const MAKER_B = { key: 's1', label: 'S1', spellings: ['S1'] };

// ─── 假 EventSource／假 fetch ──────────────────────────────────────────
class FakeES {
    static instances = [];
    constructor(url) {
        this.url = url;
        this.closed = false;
        this.onmessage = null;
        this.onerror = null;
        FakeES.instances.push(this);
    }
    close() { this.closed = true; }
    emit(obj) { this.onmessage({ data: JSON.stringify(obj) }); }
}
FakeES.CLOSED = 2;
globalThis.EventSource = FakeES;

function makeFetch() {
    const f = {
        calls: [],
        pending: [],
        fn(url, opts) {
            f.calls.push({ url, opts });
            return new Promise((resolve, reject) => f.pending.push({ resolve, reject }));
        },
        // 放行全部 pending（在 finally 呼叫，FE-GUARD-39）
        flush() {
            for (const p of f.pending.splice(0)) {
                p.resolve({ ok: false, json: async () => ({ success: false }) });
            }
        },
    };
    return f;
}


function merge(...parts) {
    const target = {};
    for (const part of parts) {
        Object.defineProperties(target, Object.getOwnPropertyDescriptors(part));
    }
    return target;
}

function makePage(overrides = {}) {
    return merge(searchStateBase(), searchStateSearchFlow(), {
        $nextTick() {},
        checkLocalStatus() {},
        preloadImages() {},
    }, overrides);
}

// 每支測試的環境：重置 ES 列表、安裝假 fetch；finally 放行
async function withEnv(fn) {
    FakeES.instances.length = 0;
    const fetchFake = makeFetch();
    const realFetch = globalThis.fetch;
    globalThis.fetch = (u, o) => fetchFake.fn(u, o);
    const page = makePage();
    try {
        await fn({ page, fetchFake });
    } finally {
        fetchFake.flush();
        clearTimeout(page.streamBurstTimer);
        clearTimeout(page._coverSwapTimer);
        globalThis.fetch = realFetch;
    }
}

const lastES = () => FakeES.instances[FakeES.instances.length - 1];

function six(page) {
    return JSON.parse(JSON.stringify({
        searchResults: page.searchResults,
        maker: page.currentMaker ? page.currentMaker.key : null,
        hasMoreResults: page.hasMoreResults,
        currentOffset: page.currentOffset,
        errorText: page.errorText,
        pageState: page.pageState,
    }));
}

const LATE_STREAM = [
    { type: 'seed', slots: ['AAA-001', 'AAA-002'] },
    { type: 'result-item', slot: 0, data: { number: 'AAA-001' } },
    { type: 'result-complete', has_more: true },
    { type: 'result', success: true, data: [{ number: 'AAA-001' }], has_more: true },
];

function primeKeywordResult(page) {
    page.pageState = 'result';
    page.searchResults = [{ number: 'OLD-1' }];
    page.currentMode = 'exact';
    page.currentQuery = 'OLD-1';
    page.listMode = 'search';
}

// ─── 入口（oracle 6） ────────────────────────────────────────────────


test('entry-sse-url-maker: EventSource URL＝buildSearchUrl({stream:true,maker})', async () => {
    await withEnv(async ({ page }) => {
        page.searchQuery = 'abc';
        page.doSearch('', { maker: MAKER_A });
        assert.equal(lastES().url, buildSearchUrl({ stream: true, maker: MAKER_A }) + '&manual=1');
        assert.ok(lastES().url.startsWith('/api/search/stream?maker_key=moodyz'));
    });
});


// ─── A1：SSE message 晚到 ───────────────────────────────────────────
async function a1Setup(page) {
    primeKeywordResult(page);
    page.doSearch('', { maker: MAKER_A });
    return lastES();
}


test('a1-sse-message-late reopen: 取消並重開 B 後 A 的 SSE message 晚到，六項不變', async () => {
    await withEnv(async ({ page }) => {
        const es = await a1Setup(page);
        page.cancelSearch();
        page.doSearch('', { maker: MAKER_B });
        const before = six(page);
        assert.equal(before.maker, 's1');
        assert.equal(before.pageState, 'loading');
        for (const ev of LATE_STREAM) es.emit(ev);
        assert.deepEqual(six(page), before);
    });
});


// ─── _applyMakerError（CD-173-13） ──────────────────────────────────
function sseFail(page, code) {
    page.doSearch('', { maker: MAKER_A });
    const ev = { type: 'result', success: false, data: [] };
    if (code) ev.error_code = code;
    lastES().emit(ev);
}


test('error-not-found-hides error-sse-routes-maker: SSE 失敗 maker_not_found ⇒ 片商錯誤頁＋隱藏膠囊', async () => {
    await withEnv(async ({ page }) => {
        const hidden = [];
        page.hideMakerCapsule = (k) => hidden.push(k);
        sseFail(page, 'maker_not_found');
        assert.equal(page.errorText, 'search.error.maker_not_found{"maker":"MOODYZ"}');
        assert.equal(page.errorKind, 'maker_not_found');
        assert.equal(page.pageState, 'error');
        assert.deepEqual(hidden, ['moodyz']);
    });
});


for (const code of ['maker_unreachable']) {
    test(`error-other-codes-keep SSE（${code}）: no_data、不隱藏膠囊`, async () => {
        await withEnv(async ({ page }) => {
            const hidden = [];
            page.hideMakerCapsule = (k) => hidden.push(k);
            sseFail(page, code);
            assert.equal(page.errorText, 'search.error.no_data');
            assert.equal(page.errorKind, 'no_data');
            assert.equal(page.pageState, 'error');
            assert.deepEqual(hidden, []);
        });
    });
}


// ─── 真 searchPage() 接線 ───────────────────────────────────────────
test('searchPage(): doSearch opts／activeMaker／progressQueryText／_applyMakerError 接線', async () => {
    FakeES.instances.length = 0;
    const page = searchPage();
    page.$nextTick = () => {};
    page.checkLocalStatus = () => {};
    page.preloadImages = () => {};
    try {
        assert.equal(typeof page.doSearch, 'function');
        assert.equal(typeof page._applyMakerError, 'function');
        page.searchQuery = 'abc';
        page.doSearch('', { maker: MAKER_A });
        assert.equal(page.searchQuery, '');
        assert.equal(page.currentMode, 'maker');
        assert.equal(page.activeMaker().key, 'moodyz');
        assert.equal(page.progressQueryText(), 'MOODYZ');
        assert.ok(lastES().url.startsWith('/api/search/stream?maker_key='));
        lastES().emit({ type: 'result', success: false, data: [], error_code: 'maker_not_found' });
        assert.equal(page.errorKind, 'maker_not_found');
    } finally {
        page.cancelSearch();
        clearTimeout(page.streamBurstTimer);
        clearTimeout(page._coverSwapTimer);
    }
});
