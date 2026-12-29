import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.document = {
    addEventListener() {},
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
};
globalThis.window.t = (k, p) => (p ? `${k}${JSON.stringify(p)}` : k);
globalThis.URL.createObjectURL = () => 'blob:mock';
globalThis.URL.revokeObjectURL = () => {};

register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
const { searchPage } = await import('../main.js');

const tick = () => new Promise(r => setTimeout(r, 0));
const deferred = () => { let resolve; return { promise: new Promise(r => { resolve = r; }), resolve }; };
const mkFile = (path, overrides = {}) => {
    const filename = path.split('/').pop();
    const number = filename.replace('.mp4', '');
    return {
        path, filename, number, searched: true, scraped: false, has_nfo: false,
        searchResults: [{ number, title: 'Title' }], selectedCandidateIndex: 0, chineseTitle: '',
        ...overrides,
    };
};

function setup(files, { onScrape } = {}) {
    const probes = { sent: [], es: 0, parse: [], filter: 0, img: 0, click: 0, closed: [] };
    globalThis.EventSource = class { constructor() { probes.es++; this.onmessage = null; this.onerror = null; } close() {} };
    globalThis.fetch = async (url) => {
        if (String(url).includes('/api/search/filter-files')) { probes.filter++; return { ok: true, json: async () => ({ success: false }) }; }
        if (String(url).includes('/api/image-search')) { probes.img++; return { ok: true, json: async () => ({ success: false }) }; }
        return { ok: true, json: async () => ({ success: true, data: [] }) };
    };
    window.SearchFile = {
        fileChineseTitle: f => f?.chineseTitle ?? null,
        detectSuffixes: () => [],
        extractChineseTitle: () => '',
        parseFilenames: async (names) => { probes.parse.push(names); return names.map(n => ({ filename: n, number: n.replace('.mp4', ''), has_subtitle: false })); },
        scrapeFile: async (file, meta) => { probes.sent.push(file.path); return onScrape ? await onScrape(file, meta) : { success: true }; },
    };
    const page = searchPage();
    page.fileList = files;
    page.listMode = 'file';
    page.appConfig = { translate: { enabled: false } };
    page.hasJapanese = () => false;
    page.showToast = () => {};
    page.saveState = () => {};
    page.switchToFile = () => {};
    page.$nextTick = (fn) => fn();
    page.$refs = {};
    page.$el = { querySelector: () => null };
    page.closeSampleGallery = () => probes.closed.push('gallery');
    page.closeLightbox = () => probes.closed.push('lightbox');
    page.closeWishlistLightbox = () => probes.closed.push('wishlist');
    page.openRescrape = () => {};
    const el = { click: () => probes.click++ };
    const entries = [
        { name: 'doSearch', run: () => page.doSearch('ABC-001'), count: () => probes.es, expect: 1 },
        { name: 'imgSearchOnClear', run: () => page.imgSearchOnClear(), count: () => (page.fileList.length === 0 ? 1 : 0), expect: 1 },
        {
            name: 'handleFileDrop',
            run: () => { const fs = [{ name: 'DROP-1.mp4' }]; page.handleFileDrop(fs); fs.length = 0; },
            count: () => probes.parse.filter(a => a[0] === 'DROP-1.mp4').length,
            expect: 1,
        },
        { name: 'setFileList', run: () => page.setFileList(['/x/NEW-1.mp4']), count: () => probes.filter, expect: 1 },
        { name: 'imgSearchStart', run: () => page.imgSearchStart(new File(['x'], 'a.png', { type: 'image/png' })), count: () => probes.img, expect: 1 },
        { name: '_holdSourcePick', run: () => page._holdSourcePick?.(el), count: () => probes.click, expect: 1 },
        { name: 'recentPick', run: () => { page.searchQuery = 'KEEP-1'; page.recentPick('REC-001'); }, count: () => probes.es, expect: 1, beforeAccept: () => assert.equal(page.searchQuery, 'KEEP-1', 'recentPick: 詢問當下不該改寫 searchQuery'), afterAccept: () => assert.equal(page.searchQuery, 'REC-001', 'recentPick: 停下來後應寫入 REC-001') },
    ];
    return { page, probes, entries };
}

test('[leave-ask] 整理中各入口先問（繼續整理／停下來／不問／連按／跑完自動照做）', async () => {
    // 1. 每個入口：整理中先問（當下探針 0）→ 停下來（未放行即執行 1 次、isOrganizing=false、放行後只送 1 部）
    for (let i = 0; i < 7; i++) {
        const A = mkFile('/a.mp4'); const B = mkFile('/b.mp4');
        const gate = deferred();
        const { page, probes, entries } = setup([A, B], {
            onScrape: async (f) => { if (f === A) await gate.promise; return { success: true }; },
        });
        const entry = entries[i];
        const run = page.scrapeAll();
        try {
            await tick();
            assert.deepEqual(probes.sent, ['/a.mp4'], `${entry.name}: 應已送出第 1 部`);
            page.sampleGalleryOpen = true; page.lightboxOpen = true; page.wishlistLightboxOpen = true;
            entry.run();
            assert.equal(page.scrapeConfirm?.open, true, `${entry.name}: 整理中應開確認窗`);
            assert.equal(entry.count(), 0, `${entry.name}: 詢問當下不該執行動作`);
            entry.beforeAccept?.();
            assert.deepEqual(probes.closed, ['gallery', 'lightbox', 'wishlist'], `${entry.name}: 應依序關三個浮層`);
            page.acceptScrapeConfirm?.();
            assert.equal(page.isOrganizing(), false, `${entry.name}: 停下來後立即為非整理中`);
            assert.equal(entry.count(), entry.expect, `${entry.name}: 未放行前動作應已執行恰 1 次`);
            entry.afterAccept?.();
        } finally { gate.resolve(); await run; }
        assert.deepEqual(probes.sent, ['/a.mp4'], `${entry.name}: 放行後不應送第 2 部`);
    }

    // 2. 繼續整理：保留 searchQuery／fileList，放行後第 2 部有送出
    {
        const A = mkFile('/a.mp4'); const B = mkFile('/b.mp4');
        const gate = deferred();
        const { page, probes, entries } = setup([A, B], {
            onScrape: async (f) => { if (f === A) await gate.promise; return { success: true }; },
        });
        page.searchQuery = 'KEEP-1';
        const run = page.scrapeAll();
        try {
            await tick();
            entries[0].run();
            assert.equal(page.scrapeConfirm?.open, true);
            page.cancelScrapeConfirm?.();
            assert.equal(page.scrapeConfirm?.open, false);
            assert.equal(probes.es, 0);
            assert.equal(page.searchQuery, 'KEEP-1');
            assert.deepEqual(page.fileList.map(f => f.path), ['/a.mp4', '/b.mp4']);
        } finally { gate.resolve(); await run; }
        assert.deepEqual(probes.sent, ['/a.mp4', '/b.mp4']);
    }

    // 3. 沒在整理 / 已停止 → 不問、不關浮層
    for (const stopped of [false, true]) {
        const A = mkFile('/a.mp4'); const B = mkFile('/b.mp4');
        const gate = deferred();
        const { page, probes, entries } = setup([A, B], {
            onScrape: async (f) => { if (f === A) await gate.promise; return { success: true }; },
        });
        const run = stopped ? page.scrapeAll() : null;
        try {
            if (stopped) { await tick(); page.stopScrapeAll(); }
            page.lightboxOpen = true;
            entries[0].run();
            assert.equal(page.scrapeConfirm?.open, false);
            assert.equal(probes.es, 1);
            assert.deepEqual(probes.closed, []);
        } finally { gate.resolve(); if (run) await run; }
    }

    // 4. 連續兩個入口 → 只照做最後一個，且恰一次
    {
        const A = mkFile('/a.mp4'); const B = mkFile('/b.mp4');
        const gate = deferred();
        const { page, probes, entries } = setup([A, B], {
            onScrape: async (f) => { if (f === A) await gate.promise; return { success: true }; },
        });
        const run = page.scrapeAll();
        try {
            await tick();
            entries[0].run(); // doSearch
            entries[3].run(); // setFileList
            page.acceptScrapeConfirm?.();
            assert.equal(probes.es, 0);
            assert.equal(probes.filter, 1);
        } finally { gate.resolve(); await run; }
    }

    // 5. 整理自己跑完時 stop 窗還開著 → 自動關、照做一次
    {
        const A = mkFile('/a.mp4');
        const gate = deferred();
        const { page, probes, entries } = setup([A], {
            onScrape: async () => { await gate.promise; return { success: true }; },
        });
        const run = page.scrapeAll();
        try {
            await tick();
            entries[0].run();
            assert.equal(page.scrapeConfirm?.open, true);
        } finally { gate.resolve(); await run; }
        assert.equal(page.scrapeConfirm?.open, false);
        assert.equal(probes.es, 1);
    }
});

test('[redo-ask] 已整理那列按整理／重試先問（取消、確定、清單變動、不在清單）', async () => {
    // 1. 取消後沒送、狀態不變
    {
        const org = mkFile('/org.mp4', { has_nfo: true, scrapeStatus: 'done', selectedCandidateIndex: 0 });
        const { page, probes } = setup([org]);
        await page.scrapeSingle(0);
        assert.equal(page.scrapeConfirm?.open, true);
        assert.equal(page.scrapeConfirm?.kind, 'redo');
        assert.deepEqual(probes.sent, []);
        page.cancelScrapeConfirm?.();
        assert.equal(page.scrapeConfirm?.open, false);
        assert.equal(org.isScraping, undefined);
        assert.equal(org.scrapeStatus, 'done');
        assert.equal(org.selectedCandidateIndex, 0);
        assert.deepEqual(probes.sent, []);
    }

    // 2. 重試（has_nfo + failed）確定後只送一次；清單前面插一列仍送原本那部
    {
        const org = mkFile('/org-retry.mp4', { has_nfo: true, scrapeStatus: 'failed' });
        const head = mkFile('/head.mp4');
        const { page, probes } = setup([org]);
        await page.scrapeSingle(0);
        assert.equal(page.scrapeConfirm?.open, true);
        page.fileList.unshift(head);
        await page.acceptScrapeConfirm?.();
        await tick();
        assert.deepEqual(probes.sent, ['/org-retry.mp4']);
    }

    // 3. 那列不在清單 → 只關窗、不送出
    {
        const org = mkFile('/gone.mp4', { has_nfo: true });
        const { page, probes } = setup([org]);
        await page.scrapeSingle(0);
        page.fileList.splice(0, 1);
        page.acceptScrapeConfirm?.();
        await tick();
        assert.equal(page.scrapeConfirm?.open, false);
        assert.deepEqual(probes.sent, []);
    }
});
