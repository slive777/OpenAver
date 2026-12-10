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
