// TASK-234b-T3：搜尋頁先還原、存不下就清掉。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';

function deferred() {
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    return { promise, resolve };
}

function makeWatchStub(state) {
    const watchers = [];
    const evalGetter = (getter) => (typeof getter === 'function' ? getter() : state[getter]);
    state.$watch = (getter, cb) => {
        watchers.push({ getter, cb, prev: evalGetter(getter) });
    };
    return () => {
        for (const w of watchers) {
            const next = evalGetter(w.getter);
            if (typeof next === 'object' && next !== null ? true : next !== w.prev) {
                const prev = w.prev;
                w.prev = next;
                w.cb(next, prev);
            }
        }
    };
}

const card = (number, extra = {}) => ({
    number,
    title: extra.title ?? number,
    actors: [],
    tags: [],
    cover: '',
    ...extra,
});

test('ret_results_before_config', async () => {
    const cfg = deferred();
    const page = await openPage('search', (method, path) => {
        if (path === '/api/config') return cfg.promise;
        if (path === '/api/config/format-variables') return { variables: [] };
        if (path === '/api/wishlist/count') return { count: 0 };
        return { success: true };
    });
    const s = page.state;
    sessionStorage.setItem(s.STATE_KEY, JSON.stringify({
        searchResults: [card('SSIS-001', { title: 'Test Title' })],
        currentIndex: 0,
        currentQuery: 'SSIS-001',
        listMode: 'search',
        displayMode: 'detail',
    }));

    const initPromise = s.init();
    try {
        assert.equal(s.pageState, 'result', '設定未到前應已還原結果頁');
        assert.equal(s.searchResults.length, 1, '設定未到前應看得到剛才的結果');
        assert.equal(s.searchResults[0].number, 'SSIS-001');
    } finally {
        cfg.resolve({ success: true, data: {} });
        await initPromise;
        sessionStorage.removeItem(s.STATE_KEY);
    }
});

test('ret_organize_waits_for_config', async () => {
    const cfg = deferred();
    const page = await openPage('search', (method, path, body) => {
        if (path === '/api/config') return cfg.promise;
        if (path === '/api/config/format-variables') return { variables: [] };
        if (path === '/api/wishlist/count') return { count: 0 };
        if (path === '/api/translate') {
            return {
                success: true,
                result: body.kind === 'plot' ? '翻譯後的簡介' : '翻譯後的片名',
            };
        }
        if (path === '/api/scrape-single') return { success: true };
        return { success: true };
    });
    await import('../file.js');
    const s = page.state;
    s.listMode = 'file';
    s.currentFileIndex = 0;
    s.currentIndex = 0;
    const item = card('ABC-123', {
        title: 'これは日本語のタイトルです',
        _summary: 'これは日本語の紹介です',
    });
    s.fileList = [{
        path: '/下載/ABC-123.mp4',
        filename: 'ABC-123.mp4',
        number: 'ABC-123',
        searched: true,
        scraped: false,
        searchResults: [item],
        selectedCandidateIndex: 0,
        has_nfo: false,
        skipReason: '',
        user_tags: [],
    }];
    s.searchResults = [item];

    const initPromise = s.init();
    const scrapePromise = s.scrapeSingle(0);
    try {
        // 先放行設定，整理應該等到設定回來才讀 appConfig.translate.enabled
        cfg.resolve({ success: true, data: { translate: { enabled: true } } });
        await scrapePromise;

        const sent = page.sent('POST', '/api/scrape-single');
        assert.equal(sent.length, 1, '應送出一次整理請求');
        assert.equal(sent[0].body.metadata.translated_title, '翻譯後的片名', '送出整理前應先翻譯片名');
        assert.equal(sent[0].body.metadata.translated_summary, '翻譯後的簡介', '送出整理前應先翻譯簡介');
    } finally {
        cfg.resolve({ success: true, data: { translate: { enabled: true } } });
        await Promise.allSettled([initPromise, scrapePromise]);
    }
});

test('ret_quota_clears_saved', async () => {
    const page = await openPage('search');
    const s = page.state;
    sessionStorage.setItem(s.STATE_KEY, JSON.stringify({
        searchResults: [card('OLD-001')],
        currentIndex: 0,
        listMode: 'search',
        displayMode: 'detail',
    }));
    const originalSetItem = sessionStorage.setItem;
    sessionStorage.setItem = () => {
        const err = new Error('QuotaExceededError');
        err.name = 'QuotaExceededError';
        throw err;
    };
    try {
        s.searchResults = [card('NEW-002')];
        assert.doesNotThrow(() => s.saveState(), '存檔容量不足時不得把例外往外丟');
        assert.equal(sessionStorage.getItem(s.STATE_KEY), null, '存不下時應清掉舊存檔');
    } finally {
        sessionStorage.setItem = originalSetItem;
        sessionStorage.removeItem(s.STATE_KEY);
    }
});

test('ret_switch_before_config_closes_input', async () => {
    const cfg = deferred();
    const page = await openPage('search', (method, path) => {
        if (path === '/api/config') return cfg.promise;
        if (path === '/api/config/format-variables') return { variables: [] };
        if (path === '/api/wishlist/count') return { count: 0 };
        return { success: true };
    });
    const s = page.state;
    const flushWatchers = makeWatchStub(s);
    s.listMode = 'search';
    s.displayMode = 'detail';
    s.pageState = 'result';
    s.searchResults = [card('AAA-001'), card('AAA-002')];
    s.currentIndex = 0;

    const initPromise = s.init();
    try {
        s.addingTag = true;
        flushWatchers();
        assert.equal(s.addingTag, true, '換片前標籤框應為開啟');

        await s.navigate(1);
        flushWatchers();
        assert.equal(s.addingTag, false, '設定未到前換下一筆應關掉標籤框');
    } finally {
        cfg.resolve({ success: true, data: {} });
        await initPromise;
    }
});
