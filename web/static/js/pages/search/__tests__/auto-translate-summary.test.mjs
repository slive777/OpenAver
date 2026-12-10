import { test } from 'node:test';
import assert from 'node:assert/strict';
import { searchStateBatch } from '../state/batch.js';

globalThis.window = globalThis;
globalThis.document = { getElementById: () => null, querySelectorAll: () => [] };
window.t = (key) => key;

const original = 'これは日本語の紹介です';
const translated = '這是中文簡介';

function makeFile(summary = original, extra = {}) {
    return {
        filename: 'ABC-123.mp4', path: '/library/ABC-123.mp4', searched: true,
        scraped: false, selectedCandidateIndex: 0,
        searchResults: [{ number: 'ABC-123', title: 'Title', _summary: summary, ...extra }],
    };
}

async function organize(mode, files, { enabled = true, response = { success: true, result: translated } } = {}) {
    const calls = [];
    const sent = [];
    const toasts = [];
    window.SearchFile = {
        fileChineseTitle: () => null,
        scrapeFile: async (file, metadata) => {
            sent.push(structuredClone(metadata));
            return { success: true };
        },
    };
    const state = {
        ...searchStateBatch(), fileList: files, listMode: 'file', currentFileIndex: 0,
        currentIndex: 0, searchResults: [], appConfig: { translate: { enabled } },
        scrapeProgress: { total: 0, processed: 0, isProcessing: false },
        hasJapanese: text => /[\u3040-\u30ff]/.test(text || ''),
        async translateWithOllama(...args) {
            calls.push(args);
            if (response instanceof Error) throw response;
            return response;
        },
        showToast(...args) { toasts.push(args); },
        $nextTick(fn) { fn(); }, scrapePercent() { return 0; }, _resetCoverState() {},
    };
    if (mode === 'batch') await state.scrapeAll();
    else await state.scrapeSingle(0);
    return { calls: calls.filter(call => call[3] === 'plot'), sent, toasts };
}

test('test_auto_translate_summary_reaches_organize_metadata', async () => {
    for (const mode of ['single', 'batch']) {
        const files = [makeFile(), ...(mode === 'batch' ? [makeFile('別の紹介です')] : [])];
        const { calls, sent } = await organize(mode, files);
        assert.equal(calls.length, files.length, `${mode}: plot translation count`);
        for (let i = 0; i < files.length; i++) {
            assert.equal(calls[i][0], files[i].searchResults[0]._summary);
            assert.equal(calls[i][1], 'translate');
            assert.equal(calls[i][3], 'plot');
            assert.equal(sent[i].translated_summary, translated);
            assert.equal(Object.hasOwn(files[i].searchResults[0], 'translated_summary'), false);
        }
    }
});

test('test_summary_not_translated_when_gate_closed', async () => {
    for (const mode of ['single', 'batch']) {
        const control = await organize(mode, [makeFile()]);
        assert.equal(control.calls.length, 1, `${mode}: enabled control`);
        const cases = [
            { file: makeFile(original, { translated_summary: '手動譯文' }), expected: '手動譯文' },
            { file: makeFile(), enabled: false },
            { file: makeFile('') },
            { file: makeFile('中文簡介') },
            { file: { ...makeFile(), searchResults: [], blankCard: { number: 'ABC-123', title: 'Title', _summary: original } } },
        ];
        for (const item of cases) {
            const { calls, sent } = await organize(mode, [item.file], { enabled: item.enabled ?? true });
            assert.equal(calls.length, 0, `${mode}: closed gate`);
            assert.equal(sent.length, 1);
            assert.equal(sent[0].translated_summary, item.expected);
        }
    }
});

test('test_summary_translate_failure_never_blocks_organize', async () => {
    for (const mode of ['single', 'batch']) {
        for (const response of [{ success: false }, new Error('translation failed'), { success: true, result: original }, { success: true, skipped: true }]) {
            const control = await organize(mode, [makeFile()], { enabled: false });
            const file = makeFile();
            const result = await organize(mode, [file], { response });
            assert.equal(result.calls.length, 1, `${mode}: failure path was invoked`);
            assert.equal(result.sent.length, 1);
            assert.equal(Object.hasOwn(result.sent[0], 'translated_summary'), false);
            assert.equal(file.scrapeStatus, 'done');
            assert.equal(result.toasts.some(toast => toast[0] === 'search.toast.scrape_failed'), false);
            assert.deepEqual(result.toasts, control.toasts);
        }
    }
});
