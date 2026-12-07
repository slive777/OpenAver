import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
await import('../file.js');
const { searchStateResultCard } = await import('../state/result-card.js');

test('file_chinese_title_gate_follows_candidate_actors', () => {
    for (const [filename, number, actor, before] of [
        ['ABC-123 司馬南宮上官.mp4', 'ABC-123', '司馬南宮上官', false],
        ['三上悠亜-SSIS-001.mp4', 'SSIS-001', '三上悠亜', true],
    ]) {
        const file = { filename, number, searchResults: [] };
        const state = {
            ...searchStateResultCard(), listMode: 'file', fileList: [file], currentFileIndex: 0, currentIndex: 0,
            appConfig: { translate: { enabled: true } }, hasJapanese: () => true,
            isBatchTranslating: () => false, current: () => file.searchResults[state.currentIndex] || { title: 'テスト' },
        };
        assert.equal(!!state.canTranslate(), before);
        file.searchResults = [{ title: 'テスト', actors: [actor] }, { title: 'テスト', actors: [] }];
        assert.equal(!!state.canTranslate(), true);
        state.currentIndex = 1;
        assert.equal(!!state.canTranslate(), before);
    }
});
