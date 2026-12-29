import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
window.t = (k, params) => (params ? `${k}${JSON.stringify(params)}` : k);
globalThis.document = {
    getElementById: () => null,
    querySelector: () => null,
    querySelectorAll: () => [],
};

register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
const { searchStateBatch } = await import('../state/batch.js');
const { searchStateResultCard } = await import('../state/result-card.js');
const { searchStateNavigation } = await import('../state/navigation.js');

const HAS_JAPANESE_RE = /[\u3040-\u309F\u30A0-\u30FF]/;
const tick = () => new Promise(r => setTimeout(r, 0));

function makeDeferred() {
    let resolve;
    const promise = new Promise(r => { resolve = r; });
    return { promise, resolve };
}

function makeFile(path, candidateOverrides = {}, fileOverrides = {}) {
    const num = path.split('/').pop().replace('.mp4', '');
    return {
        filename: path.split('/').pop(),
        path,
        number: num,
        searched: true,
        scraped: false,
        has_nfo: false,
        searchResults: [{
            number: num,
            title: 'テスト題',
            translated_title: '',
            actors: ['舊演員'],
            ...candidateOverrides,
        }],
        selectedCandidateIndex: 0,
        chineseTitle: '',
        user_tags: [],
        ...fileOverrides,
    };
}

function makeState(fileList, { onTranslate, onScrape, provider = 'ollama', translateEnabled = true } = {}) {
    const calls = {
        titleCalls: [],
        sent: [],
        toasts: [],
    };
    window.SearchFile = {
        fileChineseTitle: (file) => file?.chineseTitle ?? null,
        scrapeFile: async (file, metadata) => {
            calls.sent.push({ ...metadata });
            if (onScrape) {
                const res = await onScrape(file, metadata);
                if (res !== undefined) return res;
            }
            return { success: true };
        },
    };
    const state = {
        ...searchStateBatch(),
        ...searchStateResultCard(),
        fileList,
        listMode: 'file',
        currentFileIndex: 0,
        currentIndex: 0,
        searchResults: [],
        isScrapeAllProcessing: false,
        scrapeStopRequested: false,
        scrapeProgress: { total: 0, processed: 0, isProcessing: false },
        appConfig: { translate: { enabled: translateEnabled, provider } },
        duplicateModalOpen: false,
        duplicateTarget: '',
        isTranslating: false,
        editingTitle: false,
        editedTitleValue: '',
        editingChineseTitle: false,
        editedChineseTitleValue: '',
        editingActors: false,
        editedActorsValue: '',
        _editSourceTitle: null,
        _editSourceChineseTitle: null,
        _editSourceActors: null,
        _editInitialTitle: '',
        _editInitialChineseTitle: '',
        _editInitialActors: '',
        addingTag: false,
        newTagValue: '',
        $refs: {},
        $nextTick(fn) { fn(); },
        saveState() {},
        showToast(msg, type, duration) {
            calls.toasts.push({ msg, type, duration });
        },
        _resetCoverState() {},
        scrapePercent() { return 0; },
        hasJapanese: (t) => HAS_JAPANESE_RE.test(t),
        async translateWithOllama(text, mode, metadata, kind = 'title', batchRemaining) {
            if (kind !== 'plot') {
                calls.titleCalls.push({ text, mode, metadata, kind, batchRemaining });
            }
            if (onTranslate) {
                return await onTranslate(text, mode, metadata, kind, batchRemaining);
            }
            return { success: true, result: '機翻' };
        },
    };
    return { state, calls };
}

test('[keep-title] 手改或翻過的片名整理時不被重翻蓋掉', async () => {
    // 1. 單片：翻過（候選只有 translated_title、沒有 _titleEdited）
    {
        const f = makeFile('/single-translated.mp4', { translated_title: '已有譯名' });
        const { state, calls } = makeState([f]);
        await state.scrapeSingle(0);
        assert.equal(calls.titleCalls.length, 0, '單片已有 translated_title 不應重翻');
        assert.equal(calls.sent[0].translated_title, '已有譯名');
    }

    // 2. 批次：翻過（候選只有 translated_title、沒有 _titleEdited）
    {
        const f = makeFile('/batch-translated.mp4', { translated_title: '批次譯名' });
        const { state, calls } = makeState([f]);
        await state.scrapeAll();
        assert.equal(calls.titleCalls.length, 0, '批次已有 translated_title 不應重翻');
        assert.equal(calls.sent[0].translated_title, '批次譯名');
    }

    // 3. 單片：按 ✓ 改字 → 不翻
    {
        const f = makeFile('/edited.mp4');
        const { state, calls } = makeState([f]);
        state.startEditTitle();
        state.editedTitleValue = 'テスト手改';
        state.confirmEditTitle();
        await state.scrapeSingle(0);
        assert.equal(calls.titleCalls.length, 0, '手改過片名不應自動翻');
        assert.equal(calls.sent[0].title, 'テスト手改');
        assert.equal(calls.sent[0].translated_title, '');
    }

    // 4. 單片：按 ✓ 沒改字 → 照舊翻 1 次
    {
        const f = makeFile('/unchanged.mp4');
        const { state, calls } = makeState([f]);
        state.startEditTitle();
        state.confirmEditTitle();
        await state.scrapeSingle(0);
        assert.equal(calls.titleCalls.length, 1, '開框沒改字按 ✓ 仍應自動翻 1 次');
        assert.equal(calls.sent[0].translated_title, '機翻');
    }

    // 5. 單片：沒翻過 → 翻 1 次
    {
        const f = makeFile('/fresh.mp4');
        const { state, calls } = makeState([f]);
        await state.scrapeSingle(0);
        assert.equal(calls.titleCalls.length, 1, '沒翻過應自動翻 1 次');
        assert.equal(calls.sent[0].translated_title, '機翻');
    }
});

test('[pending-edit] 打到一半沒按 ✓ 就整理，送出的是打的字；沒改字仍照舊翻', async () => {
    // 1. 單片：片名與演員框都打字不按 ✓
    {
        const f = makeFile('/s-edit.mp4');
        const { state, calls } = makeState([f]);
        state.startEditTitle();
        state.editedTitleValue = '單片手改';
        state.startEditActors();
        state.editedActorsValue = '演員甲, 演員乙';
        await state.scrapeSingle(0);
        assert.equal(calls.sent[0].title, '單片手改');
        assert.deepEqual(calls.sent[0].actors, ['演員甲', '演員乙']);
        assert.equal(calls.titleCalls.length, 0, '手改片名確認後不應自動翻');
    }

    // 2. 單片：開片名框沒改字不按 ✓ → 照舊翻 1 次
    {
        const f = makeFile('/s-unchanged.mp4');
        const { state, calls } = makeState([f]);
        state.startEditTitle();
        await state.scrapeSingle(0);
        assert.equal(calls.titleCalls.length, 1, '開框沒改字仍應翻 1 次');
        assert.equal(calls.sent[0].translated_title, '機翻');
    }

    // 3. 批次開始前：停在第 2 部開片名與演員框打字不按 ✓
    {
        const f1 = makeFile('/b-edit-1.mp4', { translated_title: '已有1' });
        const f2 = makeFile('/b-edit-2.mp4');
        const { state, calls } = makeState([f1, f2]);
        state.currentFileIndex = 1;
        state.startEditTitle();
        state.editedTitleValue = '批次手改';
        state.startEditActors();
        state.editedActorsValue = '批次演員';
        await state.scrapeAll();
        assert.equal(calls.sent[1].title, '批次手改');
        assert.deepEqual(calls.sent[1].actors, ['批次演員']);
        assert.equal(calls.titleCalls.length, 0);
    }

    // 4. 批次整理第 1 部時，在第 2 部開框打字不按 ✓ → 第 2 部送出的是打的字
    {
        const f1 = makeFile('/b1.mp4', { translated_title: '已有1' });
        const f2 = makeFile('/b2.mp4', { title: 'テスト二' });
        const gate = makeDeferred();
        let f1Started = false;
        const { state, calls } = makeState([f1, f2], {
            onScrape: async (file) => {
                if (file === f1) {
                    f1Started = true;
                    await gate.promise;
                }
                return { success: true };
            },
        });
        const run = state.scrapeAll();
        try {
            await tick();
            assert.equal(f1Started, true, '應先掛在第 1 部的 scrapeFile');
            state.currentFileIndex = 1;
            state.currentIndex = 0;
            state.startEditTitle();
            state.editedTitleValue = '途中手改二';
            state.startEditActors();
            state.editedActorsValue = '途中演員二';
        } finally {
            gate.resolve();
        }
        await run;
        assert.equal(calls.sent.length, 2);
        assert.equal(calls.sent[1].title, '途中手改二');
        assert.deepEqual(calls.sent[1].actors, ['途中演員二']);
    }
});

test('[stale-translation] 翻譯等待中做別的事，譯文不落到別片、不蓋掉正在改的那筆', async () => {
    const origFetch = globalThis.fetch;
    globalThis.fetch = async () => ({ ok: false, json: async () => ({}) });
    try {
        // 1. 換片（同檔另一個候選）：原物件拿到譯文、新候選沒有
        {
            const f = makeFile('/swap-cand.mp4');
            f.searchResults.push({ number: 'swap-cand', title: 'テストB', translated_title: '', actors: [] });
            const orig = f.searchResults[0];
            const other = f.searchResults[1];
            const gate = makeDeferred();
            const { state, calls } = makeState([f], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '舊譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1, 'Ollama 應走 translateWithOllama');
                state.currentIndex = 1;
            } finally {
                gate.resolve();
            }
            await p;
            assert.equal(orig.translated_title, '舊譯文');
            assert.equal(other.translated_title, '');
        }

        // 2. 換檔：原物件拿到譯文、另一檔沒有
        {
            const f1 = makeFile('/file1.mp4');
            const f2 = makeFile('/file2.mp4');
            const orig = f1.searchResults[0];
            const other = f2.searchResults[0];
            const gate = makeDeferred();
            const { state, calls } = makeState([f1, f2], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '檔一譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1);
                state.currentFileIndex = 1;
            } finally {
                gate.resolve();
            }
            await p;
            assert.equal(orig.translated_title, '檔一譯文');
            assert.equal(other.translated_title, '');
        }

        // 3. 移掉別的檔：原物件拿到譯文、其他物件沒有
        {
            const f1 = makeFile('/keep.mp4');
            const f2 = makeFile('/drop.mp4');
            const orig = f1.searchResults[0];
            const other = f2.searchResults[0];
            const gate = makeDeferred();
            const { state, calls } = makeState([f1, f2], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '留著譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1);
                state.fileList.splice(1, 1);
            } finally {
                gate.resolve();
            }
            await p;
            assert.equal(orig.translated_title, '留著譯文');
            assert.equal(other.translated_title, '');
        }

        // 4. 整批換清單：原物件拿到譯文、新清單物件沒有
        {
            const f1 = makeFile('/old.mp4');
            const fNew = makeFile('/new.mp4');
            const orig = f1.searchResults[0];
            const other = fNew.searchResults[0];
            const gate = makeDeferred();
            const { state, calls } = makeState([f1], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '舊批譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1);
                state.fileList = [fNew];
                state.currentFileIndex = 0;
            } finally {
                gate.resolve();
            }
            await p;
            assert.equal(orig.translated_title, '舊批譯文');
            assert.equal(other.translated_title, '');
        }

        // 5. 開框打字不按 ✓ → 放行 → 直接 scrapeSingle：送出 title 是打的字、translated_title 空
        {
            const f = makeFile('/edit-while-tr.mp4');
            const gate = makeDeferred();
            const { state, calls } = makeState([f], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '過時譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1);
                state.startEditTitle();
                state.editedTitleValue = '翻譯中手改';
            } finally {
                gate.resolve();
            }
            await p;
            await state.scrapeSingle(0);
            assert.equal(calls.sent[0].title, '翻譯中手改');
            assert.equal(calls.sent[0].translated_title, '');
        }

        // 6. 開框沒打字 → 放行：translated_title 仍空
        {
            const f = makeFile('/open-no-edit.mp4');
            const gate = makeDeferred();
            const { state, calls } = makeState([f], {
                onTranslate: async () => {
                    await gate.promise;
                    return { success: true, result: '過時譯文' };
                },
            });
            const p = state.translateWithAI();
            try {
                await tick();
                assert.equal(calls.titleCalls.length, 1);
                state.startEditTitle();
            } finally {
                gate.resolve();
            }
            await p;
            assert.equal(f.searchResults[0].translated_title, '');
        }

        // 7. 回 { success: false }：translated_title 空、showToast 1 次
        {
            const f = makeFile('/tr-fail.mp4');
            const { state, calls } = makeState([f], {
                onTranslate: async () => ({ success: false, error: 'boom' }),
            });
            await state.translateWithAI();
            assert.equal(calls.titleCalls.length, 1);
            assert.equal(f.searchResults[0].translated_title, '');
            assert.equal(calls.toasts.length, 1);
        }
    } finally {
        globalThis.fetch = origFetch;
    }
});

test('[tag-box] 標籤打到一半換片，關掉標籤框且不送出新增請求', () => {
    const origFetch = globalThis.fetch;
    let fetchCalls = 0;
    globalThis.fetch = async () => {
        fetchCalls++;
        return { ok: true, json: async () => ({ success: true, user_tags: [] }) };
    };
    try {
        const f = makeFile('/tag.mp4');
        const { state } = makeState([f]);
        state.addingTag = true;
        state.newTagValue = '半截標籤';
        searchStateNavigation()._resetPendingEdits.call(state);
        assert.equal(state.addingTag, false, '換片重置時應關掉標籤框');
        assert.equal(fetchCalls, 0, '不應送出新增標籤請求');
    } finally {
        globalThis.fetch = origFetch;
    }
});
