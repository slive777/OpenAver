import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.document = { querySelector: () => null };
window.t = key => key;
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
const { searchStateBase } = await import('../state/base.js');
const { searchStateBlankCard } = await import('../state/blank-card.js');
const { searchStateFileList } = await import('../state/file-list.js');
const { searchStateBatch } = await import('../state/batch.js');
const { searchStateResultCard } = await import('../state/result-card.js');
await import('../ui.js');

test('switch-source-target：換來源期間切檔，整理仍送出目前檔案', async () => {
    const a = { filename: 'A.mp4', path: '/videos/A.mp4', number: 'TARGET-A', searched: true,
        searchResults: [{ number: 'TARGET-A', title: 'A 舊來源' }] };
    const b = { filename: 'B.mp4', path: '/videos/B.mp4', number: 'TARGET-B', searched: true,
        searchResults: [{ number: 'TARGET-B', title: 'B 原始資料' }] };
    const s = { ...searchStateBase(), ...searchStateBlankCard(), ...searchStateFileList(), ...searchStateBatch(), ...searchStateResultCard(),
        fileList: [a, b], currentFileIndex: 0, currentIndex: 0, searchResults: a.searchResults,
        listMode: 'file', displayMode: 'detail', pageState: 'result', _candidateReplaceSeq: 0,
        _clearTimer() {}, $nextTick() {}, saveState() {}, showToast() {}, _autoTranslateSummary() {} };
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

    const makeState = (files) => ({ ...searchStateBase(), ...searchStateBlankCard(), ...searchStateFileList(),
        ...searchStateResultCard(), fileList: files, currentFileIndex: 0, currentIndex: 0,
        searchResults: files[0].searchResults, listMode: 'file', displayMode: 'detail', pageState: 'result',
        _candidateReplaceSeq: 0, _clearTimer() {}, $nextTick() {}, saveState() {}, showToast() {} });
    const startSwitch = async (context, number) => {
        let unblock;
        let started;
        const blocked = new Promise(resolve => { started = resolve; });
        let count = 0;
        globalThis.fetch = async () => ({ json: async () => {
            count++;
            if (count === 2) await new Promise(resolve => { unblock = resolve; started(); });
            return { success: true, data: [{ number, title: count === 1 ? '目前來源' : '新來源' }] };
        } });
        const pendingSwitch = window.switchSourceCore(context, number);
        await blocked;
        return { pendingSwitch, unblock };
    };

    const source = { filename: 'C.mp4', path: '/videos/C.mp4', number: 'TARGET-C', searched: true,
        searchResults: [{ number: 'TARGET-C', title: '原來源' }] };
    const blank = { filename: 'D.mp4', path: '/videos/D.mp4', number: 'TARGET-D', searched: true,
        searchResults: [], blankCard: { number: 'TARGET-D', title: '手填內容', _blank: true } };
    const other = makeState([source, blank]);
    const offscreen = await startSwitch(other, source.number);
    await other.switchToFile(1);
    const errorBefore = other.coverError;
    const seqBefore = other._candidateReplaceSeq;
    other._coverLoaded = true;
    other._coverRetried = true;
    const requestBefore = other._coverRequestId;
    assert.ok(errorBefore);
    offscreen.unblock();
    await offscreen.pendingSwitch;
    assert.equal(other.coverError, errorBefore);
    assert.equal(other._candidateReplaceSeq, seqBefore);
    assert.equal(other._coverRequestId, requestBefore);
    assert.equal(other._coverLoaded, true);
    assert.equal(other._coverRetried, true);
    assert.equal(source.searchResults[0].title, '新來源');
    assert.equal(other.current(), blank.blankCard);

    const visible = { filename: 'E.mp4', path: '/videos/E.mp4', number: 'TARGET-E', searched: true,
        searchResults: [{ number: 'TARGET-E', title: '原來源' }] };
    const onscreen = makeState([visible]);
    onscreen.coverError = '封面錯誤';
    onscreen._coverLoaded = true;
    onscreen._coverRetried = true;
    const visibleSeq = onscreen._candidateReplaceSeq;
    const visibleRequest = onscreen._coverRequestId;
    const active = await startSwitch(onscreen, visible.number);
    active.unblock();
    await active.pendingSwitch;
    assert.equal(onscreen._candidateReplaceSeq, visibleSeq + 1);
    assert.equal(onscreen._coverRequestId, visibleRequest + 1);
    assert.equal(onscreen.coverError, '');
    assert.equal(onscreen._coverLoaded, false);
    assert.equal(onscreen._coverRetried, false);
    assert.equal(onscreen.current().title, '新來源');
});
