// TASK-233b-T9：批次標籤行為測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const {
    _allVideos,
    _filteredVideos,
    _videosReady,
    _hiddenTagKeys,
    _setAllVideos,
    _setFilteredVideos,
    _setVideosReady,
    _setHiddenTagKeys,
} = await import('../state-base.js');
const { normalizeWorkItem } = await import('../work-versions.js');
const { stateWallTags } = await import('../state-wall-tags.js');
const { stateWallSelect } = await import('../state-wall-select.js');
const { stateWallJob } = await import('../state-wall-job.js');

function makeDeferred() {
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    return { promise, resolve };
}

function makeTagsFetch(resolveHandler) {
    const calls = [];
    const pending = [];
    const fn = (url, opts) => {
        const d = makeDeferred();
        const body = opts?.body ? JSON.parse(opts.body) : null;
        const entry = { url, opts, body, ...d };
        calls.push(entry);
        pending.push(d);
        if (resolveHandler) resolveHandler(entry, calls.length - 1);
        return d.promise;
    };
    fn.calls = calls;
    fn.resolveAt = (idx, status, data) => {
        assert.equal(calls.length, idx + 1, `resolveAt(${idx}) 時預期已送出 ${idx + 1} 筆請求，實際 ${calls.length}`);
        calls[idx].resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => data,
        });
    };
    fn.flushAll = (status = 200, data = { success: true, work_user_tags: [] }) => {
        for (const p of pending) {
            p.resolve({
                ok: status >= 200 && status < 300,
                status,
                json: async () => data,
            });
        }
    };
    return fn;
}

function computeNextTags(work, body) {
    const cur = Array.isArray(work.user_tags) ? work.user_tags.slice() : [];
    for (const t of (body.add || [])) {
        if (!cur.includes(t)) cur.push(t);
    }
    const rem = new Set(body.remove || []);
    return cur.filter((t) => !rem.has(t));
}

function makeSingleWork(id, user_tags = []) {
    return normalizeWorkItem({
        path: `file:///C:/${id}.mp4`,
        number: `TEST-${String(id).padStart(3, '0')}`,
        user_tags: user_tags.slice(),
        tags: '',
        tags_display: '',
    });
}

function makeTwoVersionWork(id, user_tags = []) {
    const v1 = {
        path: `file:///C:/${id}_4k.mp4`,
        number: `TEST-${String(id).padStart(3, '0')}`,
        user_tags: user_tags.slice(),
        tags: '',
        tags_display: '',
    };
    const v2 = {
        path: `file:///C:/${id}_1080p.mp4`,
        number: `TEST-${String(id).padStart(3, '0')}`,
        user_tags: user_tags.slice(),
        tags: '',
        tags_display: '',
    };
    return normalizeWorkItem({ ...v1, versions: [v1, v2] });
}

function setupEnv(works) {
    const saved = {
        fetch: globalThis.fetch,
        window: globalThis.window,
        allVideos: _allVideos.slice(),
        filteredVideos: _filteredVideos.slice(),
        videosReady: _videosReady,
        hiddenTagKeys: _hiddenTagKeys.slice(),
    };
    globalThis.window = {
        ...(saved.window || {}),
        t: (key, params) => (params ? `${key}${JSON.stringify(params)}` : key),
    };
    _setAllVideos(works);
    _setFilteredVideos(works);
    _setVideosReady(true);
    _setHiddenTagKeys([]);

    const restore = (qFetch) => {
        qFetch?.flushAll?.();
        globalThis.fetch = saved.fetch;
        if (saved.window === undefined) delete globalThis.window;
        else globalThis.window = saved.window;
        _setAllVideos(saved.allVideos);
        _setFilteredVideos(saved.filteredVideos);
        _setVideosReady(saved.videosReady);
        _setHiddenTagKeys(saved.hiddenTagKeys);
    };
    return { restore };
}

function makeComp(works, { stale = false } = {}) {
    const toasts = [];
    const comp = Object.assign({}, stateWallSelect(), stateWallJob(), stateWallTags(), {
        search: '',
        _appliedSearch: '',
        _heroCardReconcilePending: false,
        showFavoriteActresses: false,
        lightboxOpen: false,
        currentLightboxVideo: null,
        paginatedVideos: works,
        filteredCount: works.length,
        toasts,
        refilterCalls: 0,
        showToast(msg, type, duration, action) {
            toasts.push({ msg, type, duration, action });
        },
        _wallSetStale: () => stale,
        applyFilterAndSort() { this.refilterCalls += 1; },
        _pickHasInFlight: () => false,
    });
    return comp;
}

async function flushTicks(n = 10) {
    for (let i = 0; i < n; i++) {
        await Promise.resolve();
    }
}

async function settle(p, label, ms = 500) {
    let timer;
    const timeout = new Promise((_, reject) => {
        timer = setTimeout(() => {
            reject(new assert.AssertionError({ message: `${label} 超過 ${ms}ms 未完成（可能多送了未放行請求）` }));
        }, ms);
    });
    try {
        return await Promise.race([Promise.resolve(p), timeout]);
    } finally {
        clearTimeout(timer);
    }
}

test('walltags_state_click_targets', async () => {
    const w1 = makeTwoVersionWork(1, ['A']);
    const w2 = makeSingleWork(2, ['A']);
    const w3 = makeSingleWork(3, ['B']);
    const w4 = makeSingleWork(4, []);
    const works = [w1, w2, w3, w4];
    const byPath = new Map();
    for (const w of works) {
        byPath.set(w.path, w);
        for (const v of (w._versions || [])) byPath.set(v.path, w);
    }

    const { restore } = setupEnv(works);
    const qFetch = makeTagsFetch();
    globalThis.fetch = qFetch;

    try {
        const comp = makeComp(works);
        assert.equal(comp.msEnter(w1.path), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 4);

        comp.wallTagsOpen();
        assert.ok(comp.wallTags, 'wallTags 應已開啟');
        const initialOrder = comp.wallTags.items.map((i) => i.tag);
        assert.deepEqual(initialOrder, ['A', 'B']);
        assert.equal(comp.wallTags.items[0].state, 'some');
        assert.equal(comp.wallTags.items[0].have, 2);
        assert.equal(comp.wallTags.items[1].state, 'some');
        assert.equal(comp.wallTags.items[1].have, 1);

        // 1) 沒人有的標籤 C：手動插入測試對象 → 4 次 add
        comp.wallTags.items.push({ tag: 'C', have: 0, state: 'none' });
        const pAddAll = comp.wallTagsApply('C');
        for (let i = 0; i < 4; i++) {
            await flushTicks();
            const call = qFetch.calls[i];
            assert.ok(call, `應有第 ${i + 1} 筆請求`);
            assert.equal(call.url, '/api/user-tags');
            assert.deepEqual(call.body.add, ['C']);
            assert.equal(call.body.remove, undefined);
            const next = computeNextTags(byPath.get(call.body.file_path), call.body);
            qFetch.resolveAt(i, 200, { success: true, work_user_tags: next });
        }
        await flushTicks();
        assert.equal(qFetch.calls.length, 4);
        await settle(pAddAll, 'pAddAll');
        // 兩版本都應寫回 C
        assert.ok(w1._versions[0].user_tags.includes('C'));
        assert.ok(w1._versions[1].user_tags.includes('C'));
        assert.equal(comp.wallTags.items.find((i) => i.tag === 'C').state, 'all');

        // 2) 2 部有的標籤 A → 只送另 2 部 (w3, w4)，轉 'all'，順序不變
        const orderBefore = comp.wallTags.items.map((i) => i.tag);
        const startIdx = qFetch.calls.length;
        const pAddSome = comp.wallTagsApply('A');
        for (let i = 0; i < 2; i++) {
            await flushTicks();
            const call = qFetch.calls[startIdx + i];
            assert.ok(call, `應有第 ${i + 1} 筆 add 請求`);
            assert.deepEqual(call.body.add, ['A']);
            const next = computeNextTags(byPath.get(call.body.file_path), call.body);
            qFetch.resolveAt(startIdx + i, 200, { success: true, work_user_tags: next });
        }
        await flushTicks();
        assert.equal(qFetch.calls.length, startIdx + 2);
        await settle(pAddSome, 'pAddSome');
        const addedPaths = qFetch.calls.slice(startIdx).map((c) => c.body.file_path);
        assert.deepEqual(addedPaths, [w3.path, w4.path]);
        assert.equal(comp.wallTags.items.find((i) => i.tag === 'A').state, 'all');
        assert.equal(comp.wallTags.items.find((i) => i.tag === 'A').have, 4);
        assert.deepEqual(comp.wallTags.items.map((i) => i.tag), orderBefore);

        // 3) 全有的標籤 A → 4 次 remove
        const remIdx = qFetch.calls.length;
        const pRemAll = comp.wallTagsApply('A');
        for (let i = 0; i < 4; i++) {
            await flushTicks();
            const call = qFetch.calls[remIdx + i];
            assert.ok(call, `應有第 ${i + 1} 筆 remove 請求`);
            assert.deepEqual(call.body.remove, ['A']);
            assert.equal(call.body.add, undefined);
            const next = computeNextTags(byPath.get(call.body.file_path), call.body);
            qFetch.resolveAt(remIdx + i, 200, { success: true, work_user_tags: next });
        }
        await flushTicks();
        assert.equal(qFetch.calls.length, remIdx + 4);
        await settle(pRemAll, 'pRemAll');
        assert.equal(qFetch.calls.length - remIdx, 4);
        assert.equal(w1._versions[0].user_tags.includes('A'), false);
        assert.equal(w1._versions[1].user_tags.includes('A'), false);
        assert.equal(comp.wallTags.items.find((i) => i.tag === 'A').state, 'none');
    } finally {
        restore(qFetch);
    }
});

test('walltags_undo_only_changed', async () => {
    // Part A: 部分有時加、含 1 失敗 + 1 nfo_write_blocked；msExit() 後復原只送成功的、重篩一次
    const w1 = makeSingleWork(1, ['X']); // 原本就有 X
    const w2 = makeSingleWork(2, []);    // 成功（正常）
    const w3 = makeSingleWork(3, []);    // 成功（nfo_write_blocked）
    const w4 = makeSingleWork(4, []);    // 失敗
    const works = [w1, w2, w3, w4];
    const byPath = new Map(works.map((w) => [w.path, w]));

    const { restore } = setupEnv(works);
    const qFetch = makeTagsFetch();
    globalThis.fetch = qFetch;

    try {
        const comp = makeComp(works, { stale: true });
        assert.equal(comp.msEnter(w1.path), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 4);

        const pApply = comp.wallTagsApply('X');
        await flushTicks();
        assert.equal(qFetch.calls.length, 1);
        assert.equal(qFetch.calls[0].body.file_path, w2.path);
        assert.deepEqual(qFetch.calls[0].body.add, ['X']);
        qFetch.resolveAt(0, 200, { success: true, work_user_tags: computeNextTags(w2, qFetch.calls[0].body) });

        await flushTicks();
        assert.equal(qFetch.calls[1].body.file_path, w3.path);
        qFetch.resolveAt(1, 200, {
            success: true,
            nfo_write_blocked: true,
            work_user_tags: computeNextTags(w3, qFetch.calls[1].body),
        });

        await flushTicks();
        assert.equal(qFetch.calls[2].body.file_path, w4.path);
        qFetch.resolveAt(2, 200, { success: false, error: 'fail' });
        await flushTicks();
        assert.equal(qFetch.calls.length, 3);
        await settle(pApply, 'pApply');

        assert.equal(qFetch.calls.length, 3);
        const toast = comp.toasts.at(-1);
        assert.ok(toast, '應顯示摘要 toast');
        assert.equal(toast.type, 'warning');
        assert.equal(toast.duration, 8000);
        assert.ok(toast.msg.includes('tag_added_count{"count":2,"tag":"X"}'), toast.msg);
        assert.ok(toast.msg.includes('pick_failed_count{"count":1}'), toast.msg);
        assert.ok(toast.msg.includes('tag_nfo_count{"count":1}'), toast.msg);
        assert.ok(toast.action?.onClick, '應有復原鈕');

        // 離開多選後復原 → 不走 wallJob 殼，只送 w2, w3
        comp.msExit();
        assert.equal(comp.msActive, false);
        comp.refilterCalls = 0;
        const undoStart = qFetch.calls.length;
        const pUndo = toast.action.onClick();
        await flushTicks();
        // 放行前量 wallJob === null，且安靜復原進行中離頁先問
        assert.equal(comp.wallJob, null);
        const savedConfirm = globalThis.confirm;
        let confirmCalls = 0;
        globalThis.confirm = () => { confirmCalls += 1; return false; };
        try {
            assert.equal(comp.wallJobBeforeLeave(), false);
            assert.equal(confirmCalls, 1);
            assert.equal(comp.wallJobUnloadMessage(), 'showcase.wall.job_leave_warning');
        } finally {
            globalThis.confirm = savedConfirm;
        }
        assert.equal(qFetch.calls.length, undoStart + 1);
        assert.equal(qFetch.calls[undoStart].body.file_path, w2.path);
        assert.deepEqual(qFetch.calls[undoStart].body.remove, ['X']);
        qFetch.resolveAt(undoStart, 200, { success: true, work_user_tags: computeNextTags(byPath.get(w2.path), qFetch.calls[undoStart].body) });

        await flushTicks();
        assert.equal(qFetch.calls.length, undoStart + 2);
        assert.equal(qFetch.calls[undoStart + 1].body.file_path, w3.path);
        assert.deepEqual(qFetch.calls[undoStart + 1].body.remove, ['X']);
        qFetch.resolveAt(undoStart + 1, 200, { success: true, work_user_tags: computeNextTags(byPath.get(w3.path), qFetch.calls[undoStart + 1].body) });
        await flushTicks();
        assert.equal(qFetch.calls.length, undoStart + 2);
        await settle(pUndo, 'pUndo');

        assert.equal(qFetch.calls.length - undoStart, 2);
        assert.equal(comp.refilterCalls, 1);
        assert.equal(comp.wallJobBeforeLeave(), true);
        assert.equal(comp.wallJobUnloadMessage(), null);

        // Part B: 101 部 → 確認前 0 請求；第 1 個未放行時停止 → 恰 1 次；復原只送那 1 部
        const many = Array.from({ length: 101 }, (_, i) => makeSingleWork(100 + i, []));
        _setAllVideos(many);
        _setFilteredVideos(many);
        const comp2 = makeComp(many);
        const manyStart = qFetch.calls.length;
        assert.equal(comp2.msEnter(many[0].path), true);
        comp2.msSelectAll();
        assert.equal(comp2.msActive, true);
        assert.equal(comp2.msCount, 101);

        comp2.wallTagsOpen();
        assert.ok(comp2.wallTags, 'wallTags 應已開啟');

        const started = comp2.wallTagsApply('Z');
        assert.equal(started, true, '超過 100 部應回 true 進入 confirm');
        assert.equal(comp2.wallJob?.phase, 'confirm');
        assert.equal(qFetch.calls.length, manyStart, '確認前 0 請求');
        const outsideClick = { target: { closest: () => null }, preventDefault() {}, stopPropagation() {} };
        comp2.wallTagsClickCapture(outsideClick);
        assert.ok(comp2.wallTags, '確認中點旁邊不應收起小窗');

        const jobPromise = comp2.wallJobConfirm();
        await flushTicks();
        assert.equal(qFetch.calls.length, manyStart + 1, '第一個未放行前恰 1 請求');
        comp2.wallTagsClickCapture(outsideClick);
        assert.ok(comp2.wallTags, '跑著期間點旁邊不應收起小窗');
        comp2.wallJobStop();
        qFetch.resolveAt(manyStart, 200, { success: true, work_user_tags: ['Z'] });
        await flushTicks();
        assert.equal(qFetch.calls.length, manyStart + 1, '停止後不再送出新請求');
        await settle(jobPromise, 'jobPromise');

        assert.equal(qFetch.calls.length, manyStart + 1, '停止後不再送出新請求');
        const stopToast = comp2.toasts.at(-1);
        assert.ok(stopToast?.action?.onClick, '停止但已改 1 部時應有復原鈕');

        const undo2Start = qFetch.calls.length;
        const pUndo2 = stopToast.action.onClick();
        await flushTicks();
        assert.equal(qFetch.calls.length, undo2Start + 1);
        assert.equal(qFetch.calls[undo2Start].body.file_path, many[0].path);
        assert.deepEqual(qFetch.calls[undo2Start].body.remove, ['Z']);
        qFetch.resolveAt(undo2Start, 200, { success: true, work_user_tags: [] });
        await flushTicks();
        assert.equal(qFetch.calls.length, undo2Start + 1);
        await settle(pUndo2, 'pUndo2');
        assert.equal(qFetch.calls.length - undo2Start, 1);
    } finally {
        restore(qFetch);
    }
});

test('walltags_typed_ignored_cases', async () => {
    const w1 = makeSingleWork(1, ['ALL', 'PART']);
    const w2 = makeSingleWork(2, ['ALL']);
    const works = [w1, w2];
    const byPath = new Map(works.map((w) => [w.path, w]));
    const { restore } = setupEnv(works);
    const qFetch = makeTagsFetch();
    globalThis.fetch = qFetch;

    try {
        _setHiddenTagKeys(['abc']);
        const comp = makeComp(works);
        assert.equal(comp.msEnter(w1.path), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 2);

        comp.wallTagsOpen();
        assert.ok(comp.wallTags);

        // 1) 黑名單（大小寫不同）
        comp.wallTagDraft = 'ABC';
        const pBlack = comp.wallTagsSubmit({});
        await flushTicks();
        assert.equal(qFetch.calls.length, 0);
        await settle(pBlack, 'submit blacklist');
        assert.equal(comp.wallTagDraft, '');
        assert.ok(comp.toasts.some((t) => t.msg.includes('tag_blacklisted')), '黑名單應提示 tag_blacklisted');

        // 2) 全部都有
        comp.wallTagDraft = 'ALL';
        const pAll = comp.wallTagsSubmit({});
        await flushTicks();
        assert.equal(qFetch.calls.length, 0);
        await settle(pAll, 'submit all');
        assert.equal(comp.wallTagDraft, '');

        // 3) 空白
        comp.wallTagDraft = '   ';
        const pBlank = comp.wallTagsSubmit({});
        await flushTicks();
        assert.equal(qFetch.calls.length, 0);
        await settle(pBlank, 'submit blank');

        // 4) isComposing
        comp.wallTagDraft = 'NEW1';
        const pComp = comp.wallTagsSubmit({ isComposing: true });
        await flushTicks();
        assert.equal(qFetch.calls.length, 0);
        await settle(pComp, 'submit isComposing');
        assert.equal(comp.wallTagDraft, 'NEW1');

        // 5) keyCode 229
        comp.wallTagDraft = 'NEW2';
        const pIme = comp.wallTagsSubmit({ keyCode: 229 });
        await flushTicks();
        assert.equal(qFetch.calls.length, 0);
        await settle(pIme, 'submit keyCode 229');
        assert.equal(comp.wallTagDraft, 'NEW2');

        // 6) 部分有的新字 → 只加沒有的 (w2)、插清單最前
        comp.wallTagDraft = 'PART';
        // 先移除 PART 模擬清單中尚未有它，驗證成功後插最前
        comp.wallTags.items = comp.wallTags.items.filter((i) => i.tag !== 'PART');
        const pSubmit = comp.wallTagsSubmit({});
        await flushTicks();
        assert.equal(qFetch.calls.length, 1);
        assert.equal(qFetch.calls[0].body.file_path, w2.path);
        assert.deepEqual(qFetch.calls[0].body.add, ['PART']);
        qFetch.resolveAt(0, 200, { success: true, work_user_tags: computeNextTags(byPath.get(w2.path), qFetch.calls[0].body) });
        await flushTicks();
        assert.equal(qFetch.calls.length, 1);
        await settle(pSubmit, 'pSubmit');

        assert.equal(qFetch.calls.length, 1);
        assert.equal(comp.wallTags.items[0].tag, 'PART');
        assert.equal(comp.wallTags.items[0].state, 'all');
    } finally {
        restore(qFetch);
    }
});
