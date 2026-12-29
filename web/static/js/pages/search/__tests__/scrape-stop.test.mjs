import { test } from 'node:test';
import assert from 'node:assert/strict';
import { searchStateBatch } from '../state/batch.js';
import { searchStateFileList } from '../state/file-list.js';

globalThis.window = globalThis;
globalThis.document = globalThis.document || {
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
};
globalThis.window.t = (k, params) => (params ? `${k}${JSON.stringify(params)}` : k);

const tick = () => new Promise(r => setTimeout(r, 0));

function makeDeferred() {
    let resolve;
    const promise = new Promise(r => { resolve = r; });
    return { promise, resolve };
}

function makeFile(path, overrides = {}) {
    return {
        filename: path.split('/').pop(),
        path,
        number: path.split('/').pop().replace('.mp4', ''),
        searched: true,
        scraped: false,
        has_nfo: false,
        searchResults: [{ number: path.split('/').pop().replace('.mp4', ''), title: 'Title' }],
        selectedCandidateIndex: 0,
        chineseTitle: '',
        ...overrides,
    };
}

function makeBlankCard(number, title) {
    return { _blank: true, number, title, actors: [] };
}

function makeState(fileList, { onScrape, onAutoTranslateSummary } = {}) {
    const calls = {
        sent: [],
        toasts: [],
        summaryCalls: [],
    };
    window.SearchFile = {
        fileChineseTitle: (file) => file?.chineseTitle ?? null,
        scrapeFile: async (file, metadata) => {
            calls.sent.push(file.path);
            if (onScrape) {
                const res = await onScrape(file, metadata);
                if (res !== undefined) return res;
            }
            return { success: true };
        },
    };
    const state = {
        ...searchStateBatch(),
        ...searchStateFileList(),
        fileList,
        listMode: 'file',
        currentFileIndex: 0,
        currentIndex: 0,
        searchResults: [],
        isScrapeAllProcessing: false,
        scrapeProgress: { total: 0, processed: 0, isProcessing: false },
        appConfig: { translate: { enabled: false } },
        duplicateModalOpen: false,
        duplicateTarget: '',
        hasJapanese: () => false,
        switchToFile() {},
        saveState() {},
        clearAll() { this.fileList = []; },
        showToast(msg, type, duration) {
            calls.toasts.push({ msg, type, duration });
        },
        $nextTick(fn) { fn(); },
        scrapePercent() { return 0; },
        _resetCoverState() {},
        async _autoTranslateSummary(metadata, batchRemaining) {
            calls.summaryCalls.push(metadata?.number);
            if (onAutoTranslateSummary) {
                return await onAutoTranslateSummary(metadata, batchRemaining);
            }
        },
    };
    return { state, calls };
}

test('[organized-skip] 清單混著已整理與新片只送新片；只剩已整理或已整理+缺番號時告知跳過', async () => {
    // 1. 混著 has_nfo、scraped、新片
    {
        const nfoFile = makeFile('/nfo.mp4', { has_nfo: true, scraped: false });
        const scrapedFile = makeFile('/scraped.mp4', { has_nfo: false, scraped: true });
        const newFile = makeFile('/new.mp4', { has_nfo: false, scraped: false });
        const { state, calls } = makeState([nfoFile, scrapedFile, newFile]);

        await state.scrapeAll();

        assert.deepEqual(calls.sent, ['/new.mp4']);
        assert.equal(calls.toasts.length, 1);
        assert.equal(
            calls.toasts[0].msg,
            'search.toast.scrape_complete{"success":1,"failed":0}search.toast.scrape_skipped_suffix{"count":1}',
        );
    }

    // 2. 只剩已整理 (has_nfo && !scraped)
    {
        const nfoFile = makeFile('/only-nfo.mp4', { has_nfo: true, scraped: false });
        const { state, calls } = makeState([nfoFile]);

        await state.scrapeAll();

        assert.deepEqual(calls.sent, []);
        assert.deepEqual(calls.toasts.map(t => t.msg), ['search.toast.scrape_only_skipped{"count":1}']);
        assert.equal(calls.toasts[0].type, 'info');
    }

    // 3. 只剩已整理 + 缺番號
    {
        const nfoFile = makeFile('/only-nfo2.mp4', { has_nfo: true, scraped: false });
        const needNum = makeFile('/need.mp4', {
            number: '',
            searchResults: [],
            blankCard: makeBlankCard('', 'Only Title'),
        });
        const { state, calls } = makeState([nfoFile, needNum]);

        await state.scrapeAll();

        assert.deepEqual(calls.sent, []);
        assert.equal(calls.toasts.length, 1);
        assert.equal(
            calls.toasts[0].msg,
            'search.toast.number_requiredsearch.toast.scrape_skipped_suffix{"count":1}',
        );
        assert.equal(calls.toasts[0].type, 'info');
    }
});

test('[stop-no-send] 翻簡介掛住時停止與 × 不送出；單片翻譯中 × 不送出；停止後再按不重送；DoD 7 混合案例', async () => {
    // 1. 批次翻簡介掛住時按停止 → A、B 都不送；再按一次批次整理做完剩下
    {
        const A = makeFile('/a.mp4');
        const B = makeFile('/b.mp4');
        const gate = makeDeferred();
        let hangA = true;
        let summaryStarted = false;
        const { state, calls } = makeState([A, B], {
            onAutoTranslateSummary: async (meta) => {
                if (hangA && meta?.number === 'a') {
                    summaryStarted = true;
                    await gate.promise;
                }
            },
        });

        const run = state.scrapeAll();
        try {
            await tick();
            assert.equal(summaryStarted, true, '應先掛在 A 的翻簡介');
            state.stopScrapeAll?.();
        } finally {
            gate.resolve();
        }
        await run;

        assert.deepEqual(calls.sent, []);
        assert.equal(A.isScraping, false);

        // 再按一次批次整理，把剩下的做完
        hangA = false;
        await state.scrapeAll();
        assert.deepEqual(calls.sent, ['/a.mp4', '/b.mp4']);

        // 再按一次，已整理的不重送
        await state.scrapeAll();
        assert.deepEqual(calls.sent, ['/a.mp4', '/b.mp4']);
    }

    // 2. 批次翻簡介掛住時按 × 移掉 A → A 不送、B 照送
    {
        const A = makeFile('/a2.mp4');
        const B = makeFile('/b2.mp4');
        const gate = makeDeferred();
        let summaryStarted = false;
        const { state, calls } = makeState([A, B], {
            onAutoTranslateSummary: async (meta) => {
                if (meta?.number === 'a2') {
                    summaryStarted = true;
                    await gate.promise;
                }
            },
        });

        const run = state.scrapeAll();
        try {
            await tick();
            assert.equal(summaryStarted, true, '應先掛在 A2 的翻簡介');
            state.removeFile(0);
        } finally {
            gate.resolve();
        }
        await run;

        assert.deepEqual(calls.sent, ['/b2.mp4']);
    }

    // 3. 單片翻譯中按 × 移掉 → 不送出、轉圈結束
    {
        const A = makeFile('/single-a.mp4');
        const B = makeFile('/single-b.mp4');
        const gate = makeDeferred();
        let summaryStarted = false;
        const { state, calls } = makeState([A, B], {
            onAutoTranslateSummary: async (meta) => {
                if (meta?.number === 'single-a') {
                    summaryStarted = true;
                    await gate.promise;
                }
            },
        });

        const run = state.scrapeSingle(0);
        try {
            await tick();
            assert.equal(summaryStarted, true, '單片應先掛在翻簡介');
            state.removeFile(0);
        } finally {
            gate.resolve();
        }
        await run;

        assert.deepEqual(calls.sent, []);
        assert.equal(A.isScraping, false);
    }

    // 3b. 批次片名翻譯掛住時按停止 → 放行後簡介翻譯零請求、不送出、轉圈結束
    {
        const A = makeFile('/title-a.mp4', { chineseTitle: '' });
        const gate = makeDeferred();
        let titleStarted = false;
        const { state, calls } = makeState([A]);
        state.appConfig.translate.enabled = true;
        state.hasJapanese = () => true;
        state.translateWithOllama = async () => {
            titleStarted = true;
            await gate.promise;
            return { success: true, result: '中文' };
        };

        const run = state.scrapeAll();
        try {
            await tick();
            assert.equal(titleStarted, true, '應先掛在片名翻譯');
            state.stopScrapeAll?.();
        } finally {
            gate.resolve();
        }
        await run;

        assert.equal(calls.summaryCalls.length, 0);
        assert.deepEqual(calls.sent, []);
        assert.equal(A.isScraping, false);
    }

    // 4. DoD 7 混合案例（清單 13 列：1 已整理 + 批次已送 4 + 單片 4 + × 1 + 空白卡清掉 1 + 沒動 2）
    {
        const organized = makeFile('/org.mp4', { has_nfo: true, scraped: false });
        const b1 = makeFile('/b1.mp4'); // 批次成功
        const b2 = makeFile('/b2.mp4'); // 批次重複
        const b3 = makeFile('/b3.mp4'); // 批次失敗
        const b4 = makeFile('/b4.mp4'); // 批次正在搬後來成功
        const s1 = makeFile('/s1.mp4'); // 單片成功
        const s2 = makeFile('/s2.mp4'); // 單片失敗
        const s3 = makeFile('/s3.mp4'); // 單片重複
        const s4 = makeFile('/s4.mp4'); // 單片還在跑
        const rm = makeFile('/rm.mp4'); // × 移掉
        const blk = makeFile('/blk.mp4', {
            number: 'blk',
            searchResults: [],
            blankCard: makeBlankCard('blk', 'Blank Title'),
        }); // 空白卡清掉
        const u1 = makeFile('/u1.mp4'); // 沒動 1
        const u2 = makeFile('/u2.mp4', {
            number: 'u2',
            searchResults: [],
            blankCard: makeBlankCard('u2', 'U2 Blank Title'),
        }); // 沒動 2（停止那一刻仍可整理的空白卡）

        const b4Gate = makeDeferred();
        const s4Gate = makeDeferred();
        let b4Started = false;
        let s4Started = false;
        const sentByBatch = [];
        const sentBySingle = [];
        let activeBatchScrape = false;

        const { state, calls } = makeState(
            [organized, b1, b2, b3, b4, s1, s2, s3, s4, rm, blk, u1, u2],
            {
                onScrape: async (file) => {
                    if (file === b1 || file === b2 || file === b3 || file === b4) {
                        sentByBatch.push(file.path);
                    } else if (activeBatchScrape) {
                        sentByBatch.push(file.path);
                    } else {
                        sentBySingle.push(file.path);
                    }

                    if (file === b1) return { success: true };
                    if (file === b2) return { duplicate: true, duplicate_target: 'dup-b2.mp4' };
                    if (file === b3) return { success: false, error: 'fail-b3' };
                    if (file === b4) {
                        b4Started = true;
                        await b4Gate.promise;
                        return { success: true };
                    }
                    if (file === s1) return { success: true };
                    if (file === s2) return { success: false, error: 'fail-s2' };
                    if (file === s3) return { duplicate: true, duplicate_target: 'dup-s3.mp4' };
                    if (file === s4) {
                        if (!s4Started) {
                            s4Started = true;
                            await s4Gate.promise;
                        }
                        return { success: true };
                    }
                    return { success: true };
                },
            },
        );

        activeBatchScrape = true;
        const batchRun = state.scrapeAll();
        let s4Run;
        try {
            await tick();
            assert.equal(b4Started, true, '應先掛在 b4 的 scrapeFile');

            activeBatchScrape = false;
            await state.scrapeSingle(state.fileList.indexOf(s1));
            await state.scrapeSingle(state.fileList.indexOf(s2));
            await state.scrapeSingle(state.fileList.indexOf(s3));
            s4Run = state.scrapeSingle(state.fileList.indexOf(s4));
            await tick();
            assert.equal(s4Started, true, 's4 應仍在執行 scrapeFile');

            state.removeFile(state.fileList.indexOf(rm));
            blk.blankCard.title = '';

            state.stopScrapeAll?.();

            // 停止成立後、b4 還沒結束前：單片做完一部沒動的、清空另一張仍算沒動的空白卡、清掉整張清單、再停一次
            await state.scrapeSingle(state.fileList.indexOf(u1));
            u2.blankCard.title = '';
            state.fileList.splice(0, state.fileList.length);
            state.stopScrapeAll?.();
        } finally {
            b4Gate.resolve();
            s4Gate.resolve();
        }

        await batchRun;
        if (s4Run) await s4Run;

        const stopToasts = calls.toasts.filter(t => t.msg.startsWith('search.toast.scrape_stopped'));
        assert.equal(stopToasts.length, 1);
        assert.equal(
            stopToasts[0].msg,
            'search.toast.scrape_stopped{"success":2,"remaining":2}'
                + 'search.toast.scrape_stopped_failed{"failed":1}'
                + 'search.toast.scrape_stopped_duplicate{"duplicate":1}'
                + 'search.toast.scrape_skipped_suffix{"count":1}',
        );
        assert.equal(stopToasts[0].type, 'warning');
        assert.deepEqual(sentByBatch, ['/b1.mp4', '/b2.mp4', '/b3.mp4', '/b4.mp4']);
    }
});

test('[single-no-resend] 批次中用單片鈕做過（失敗、重複、還在跑）批次不重送；再按一次批次才重做沒成功的', async () => {
    const A = makeFile('/sa.mp4');
    const B = makeFile('/sb.mp4');
    const C = makeFile('/sc.mp4');
    const D = makeFile('/sd.mp4');

    const aGate = makeDeferred();
    const dGate = makeDeferred();
    let aStarted = false;
    let dStarted = false;
    let inSingle = false;
    const batchSent = [];
    const secondBatchSent = [];
    let isSecondBatch = false;

    const { state } = makeState([A, B, C, D], {
        onScrape: async (file) => {
            if (isSecondBatch) {
                secondBatchSent.push(file.path);
                return { success: true };
            }
            if (!inSingle) {
                batchSent.push(file.path);
            }
            if (file === A) {
                aStarted = true;
                await aGate.promise;
                return { success: true };
            }
            if (file === B) return { success: false, error: 'fail' };
            if (file === C) return { duplicate: true, duplicate_target: 'dup.mp4' };
            if (file === D) {
                if (!dStarted) {
                    dStarted = true;
                    await dGate.promise;
                }
                return { success: false, error: 'fail-d' };
            }
            return { success: true };
        },
    });

    const batchRun = state.scrapeAll();
    let dRun;
    try {
        try {
            await tick();
            assert.equal(aStarted, true, '批次應先掛在 A');

            inSingle = true;
            await state.scrapeSingle(1); // B 失敗
            await state.scrapeSingle(2); // C 重複
            dRun = state.scrapeSingle(3); // D 還在跑
            await tick();
            assert.equal(dStarted, true, 'D 單片應仍在執行');
            inSingle = false;
        } finally {
            aGate.resolve();
        }
        await batchRun;
        assert.deepEqual(batchSent, ['/sa.mp4']);
    } finally {
        dGate.resolve();
        if (dRun) await dRun;
    }

    // 再按一次批次：A 已完成不重送；B、C、D 沒成功的會重做
    isSecondBatch = true;
    await state.scrapeAll();
    assert.deepEqual(secondBatchSent, ['/sb.mp4', '/sc.mp4', '/sd.mp4']);
});
