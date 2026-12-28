// 218-T2：translateWithOllama 請求 body 形狀——title 凍結字串；僅 kind='plot' 才多鍵。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);

const { searchStateBatch } = await import('../state/batch.js');

// 改 translateWithOllama 之前對現行未改動程式實際產出的字面量（鍵序 text, mode, actors, number）
const FROZEN_TITLE_BODY = '{"text":"これはテストタイトルです","mode":"translate","actors":["女優A","女優B"],"number":"ABC-123"}';
const FROZEN_PLOT_BODY = '{"text":"これはテストタイトルです","mode":"translate","actors":["女優A","女優B"],"number":"ABC-123","kind":"plot"}';

const TEXT = 'これはテストタイトルです';
const META = { actors: ['女優A', '女優B'], number: 'ABC-123' };

async function captureBody(kind) {
    let raw = null;
    const orig = globalThis.fetch;
    globalThis.fetch = async (_url, opts) => {
        raw = opts.body;
        return { json: async () => ({ success: true, result: 'x' }) };
    };
    try {
        const state = searchStateBatch();
        if (kind === undefined) {
            await state.translateWithOllama(TEXT, 'translate', META);
        } else {
            await state.translateWithOllama(TEXT, 'translate', META, kind);
        }
    } finally {
        globalThis.fetch = orig;
    }
    return raw;
}

test('test_translate_body_title_frozen_string', async () => {
    const raw = await captureBody();
    assert.equal(raw, FROZEN_TITLE_BODY);
    const rawTitle = await captureBody('title');
    assert.equal(rawTitle, FROZEN_TITLE_BODY);
});

test('test_translate_body_plot_adds_kind_key', async () => {
    const raw = await captureBody('plot');
    assert.equal(raw, FROZEN_PLOT_BODY);
});

test('test_batch_loops_send_batch_remaining', async () => {
    const { stateBatch } = await import('../../scanner/state-batch.js');
    globalThis.window.t = (k) => k;
    globalThis.localStorage = { setItem() {}, removeItem() {}, getItem() { return null; } };
    globalThis.document = { getElementById: () => null, querySelectorAll: () => [] };
    await import('../file.js');

    const calls = [];
    const origFetch = globalThis.fetch;
    globalThis.fetch = async (url, opts) => {
        const parsed = opts?.body ? JSON.parse(opts.body) : {};
        calls.push([url, parsed.batch_remaining]);
        if (url === '/api/batch-enrich') {
            const chunk = new TextEncoder().encode('data: {"type":"done"}\n\n');
            let sent = false;
            return {
                ok: true,
                body: {
                    getReader: () => ({
                        read: async () => (sent ? { done: true, value: undefined } : ((sent = true), { done: false, value: chunk })),
                    }),
                },
            };
        }
        return { ok: true, json: async () => ({ success: true, result: '中文' }) };
    };

    try {
        const makeFile = (path, number) => ({
            path, number, filename: `${number}.mp4`, searched: true, scraped: false,
            searchResults: [{ number, title: 'テストタイトル', _summary: 'テストあらすじ', source: 'javlibrary' }],
            selectedCandidateIndex: 0,
        });
        const files = [makeFile('/a.mp4', 'AAA-001'), makeFile('/b.mp4', 'BBB-002')];
        const state = {
            ...searchStateBatch(),
            fileList: files, listMode: 'file', currentFileIndex: 0, currentIndex: 0,
            appConfig: { translate: { enabled: true } },
            scrapeProgress: { total: 0, processed: 0, isProcessing: false },
            isScrapeAllProcessing: false,
            hasJapanese: () => true,
            _resetCoverState() {},
            showToast() {},
            $nextTick() {},
            scrapePercent: () => 50,
            _handleDbSyncFeedback() {},
        };

        await state.scrapeAll();
        assert.deepEqual(calls, [
            ['/api/translate', 2],
            ['/api/translate', 2],
            ['/api/scrape-single', 1],
            ['/api/translate', 1],
            ['/api/translate', 1],
            ['/api/scrape-single', 0],
        ]);

        calls.length = 0;
        const singleFile = makeFile('/c.mp4', 'CCC-003');
        state.fileList = [singleFile];
        state.currentFileIndex = 0;
        await state.scrapeSingle(0);
        assert.deepEqual(calls, [
            ['/api/translate', undefined],
            ['/api/translate', undefined],
            ['/api/scrape-single', undefined],
        ]);

        calls.length = 0;
        const scanner = Object.defineProperties({}, Object.getOwnPropertyDescriptors(stateBatch()));
        scanner.missingItems = Array.from({ length: 21 }, (_, i) => ({ file_path: `/v/${i}.mp4`, number: `V-${i}` }));
        scanner.missingEnrichOffset = 0;
        scanner.clearLogs = () => {};
        scanner.addLog = () => {};
        scanner.flushLogs = () => {};
        scanner.showToast = () => {};
        scanner.checkMissing = async () => {};
        scanner._flushOnDeck = async () => {};
        scanner.$nextTick = () => {};
        await scanner.runMissingEnrich();
        assert.deepEqual(calls, [
            ['/api/batch-enrich', 1],
            ['/api/batch-enrich', 0],
        ]);
    } finally {
        globalThis.fetch = origFetch;
    }
});
