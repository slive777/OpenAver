import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.document = { querySelector: () => null };
window.t = key => key;
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
const { searchStateFileList } = await import('../state/file-list.js');
const { searchStateBatch } = await import('../state/batch.js');
const { searchStateResultCard } = await import('../state/result-card.js');
await import('../ui.js');

test('switch-source-target：換來源期間切檔，整理仍送出目前檔案', async () => {
    const a = { filename: 'A.mp4', path: '/videos/A.mp4', number: 'TARGET-A', searched: true,
        searchResults: [{ number: 'TARGET-A', title: 'A 舊來源' }] };
    const b = { filename: 'B.mp4', path: '/videos/B.mp4', number: 'TARGET-B', searched: true,
        searchResults: [{ number: 'TARGET-B', title: 'B 原始資料' }] };
    const s = { ...searchStateFileList(), ...searchStateBatch(), ...searchStateResultCard(),
        fileList: [a, b], currentFileIndex: 0, currentIndex: 0, searchResults: a.searchResults,
        listMode: 'file', displayMode: 'detail', pageState: 'result', _candidateReplaceSeq: 0,
        _resetCoverState() {}, $nextTick() {}, saveState() {}, showToast() {}, _autoTranslateSummary() {} };
    let release;
    let notifyWaiting;
    const waiting = new Promise(resolve => { notifyWaiting = resolve; });
    let calls = 0;
    globalThis.fetch = async () => ({ json: async () => {
        calls++;
        if (calls === 2) {
            await new Promise(resolve => { release = resolve; notifyWaiting(); });
            return { success: true, data: [{ number: 'TARGET-A', title: 'A 新來源' }] };
        }
        return { success: true, data: [{ number: 'TARGET-A', title: 'A 目前來源' }] };
    } });
    const pending = window.switchSourceCore(s, a.number);
    await waiting;
    await s.switchToFile(1);
    release();
    await pending;
    let sent;
    window.SearchFile = { fileChineseTitle: () => '', scrapeFile: async (file, metadata) => {
        sent = { path: file.path, metadata }; return { success: true };
    } };
    await s.scrapeSingle(1);
    assert.deepEqual(sent, { path: '/videos/B.mp4', metadata: { number: 'TARGET-B', title: 'B 原始資料' } });
    assert.deepEqual(b.searchResults[0], { number: 'TARGET-B', title: 'B 原始資料' });
    assert.equal(s.current().title, 'B 原始資料');
    assert.equal(a.searchResults[0].title, 'A 新來源');
});
