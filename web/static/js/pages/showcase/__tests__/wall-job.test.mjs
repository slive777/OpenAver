// TASK-233b-T7：長跑殼與劇照批次行為測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { _setFilteredVideos, _setVideosReady } = await import('../state-base.js');
const { stateWallSelect } = await import('../state-wall-select.js');
const { stateWallJob } = await import('../state-wall-job.js');

function makeDeferred() {
    let resolve;
    const promise = new Promise((r) => { resolve = r; });
    return { promise, resolve };
}

function makeQueueFetch(handler) {
    const calls = [];
    const pending = [];
    const fn = (url, opts) => {
        const d = makeDeferred();
        const entry = { url, opts, body: opts?.body ? JSON.parse(opts.body) : null, ...d };
        calls.push(entry);
        pending.push(d);
        if (handler) handler(entry, calls.length - 1);
        return d.promise;
    };
    fn.calls = calls;
    fn.resolveAt = (idx, status, data) => {
        assert.equal(calls.length, idx + 1, `resolveAt(${idx}) 時預期已送出 ${idx + 1} 筆請求，實際 ${calls.length}`);
        const item = calls[idx];
        item.resolve({
            ok: status >= 200 && status < 300,
            status,
            json: async () => data,
        });
    };
    fn.flushAll = (status = 200, data = { success: true, extrafanart_written: 0, lookup: 'empty' }) => {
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

function makeWork(id, extra = {}) {
    return {
        path: `file:///C:/${id}.mp4`,
        number: `TEST-${String(id).padStart(3, '0')}`,
        sample_images: [],
        ...extra,
    };
}

function makeComp(works, { refreshVideoData, onToast } = {}) {
    const toasts = [];
    const comp = Object.assign({}, stateWallSelect(), stateWallJob(), {
        search: '',
        _appliedSearch: '',
        _heroCardReconcilePending: false,
        showFavoriteActresses: false,
        paginatedVideos: works,
        filteredCount: works.length,
        toasts,
        showToast(msg, type, duration) {
            toasts.push({ msg, type, duration });
            if (onToast) onToast(msg, type, duration);
        },
        refreshVideoData: refreshVideoData || (async (w) => w),
    });
    return comp;
}

async function flushTicks(n = 8) {
    for (let i = 0; i < n; i++) {
        await new Promise((r) => setImmediate(r));
    }
}

async function settle(jobP, qf, expectedCalls, label = 'job') {
    let settled = false;
    Promise.resolve(jobP).then(
        () => { settled = true; },
        () => { settled = true; },
    );
    await flushTicks();
    if (expectedCalls !== undefined) {
        assert.equal(qf.calls.length, expectedCalls, `${label} 預期送出 ${expectedCalls} 筆請求，實際 ${qf.calls.length}`);
    }
    if (!settled) {
        assert.fail(`${label} 未能在 tick 內結束（目前請求數：${qf.calls.length}）`);
    }
    return await jobP;
}

function withEnv(fn) {
    const origFetch = globalThis.fetch;
    const origConfirm = globalThis.confirm;
    const origWindow = globalThis.window;
    const hadWindow = Object.prototype.hasOwnProperty.call(globalThis, 'window');
    globalThis.window = globalThis.window || {};
    const origT = globalThis.window.t;
    globalThis.window.t = (key, params) => (params ? `${key}:${JSON.stringify(params)}` : key);
    return Promise.resolve()
        .then(fn)
        .finally(() => {
            globalThis.fetch = origFetch;
            globalThis.confirm = origConfirm;
            if (hadWindow) {
                globalThis.window = origWindow;
                if (origWindow) origWindow.t = origT;
            } else {
                delete globalThis.window;
            }
            _setFilteredVideos([]);
            _setVideosReady(false);
        });
}

function makeClick(path) {
    const card = { getAttribute: (n) => (n === 'data-wall-path' ? path : null) };
    return {
        shiftKey: false,
        defaultPrevented: false,
        stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
        target: {
            closest(sel) {
                if (sel === '[data-wall-path]') return card;
                return null;
            },
        },
    };
}

test('walljob_stop_sends_nothing_more', () => withEnv(async () => {
    const works = [makeWork(1), makeWork(2), makeWork(3)];
    const qf = makeQueueFetch();
    globalThis.fetch = qf;
    try {
        _setFilteredVideos(works);
        _setVideosReady(true);
        // 模擬 refreshVideoData 沒改到牆上物件（回傳含劇照的 fresh，但 works[0].sample_images 仍為 []）
        const comp = makeComp(works, {
            refreshVideoData: async (w) => ({ ...w, sample_images: ['s1.jpg'] }),
        });
        assert.equal(comp.msEnter(), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 3);

        const jobP = comp.wallStillsBatch();
        assert.equal(qf.calls.length, 1);
        assert.equal(qf.calls[0].url, '/api/scraper/fetch-samples');
        assert.equal(comp.wallJob?.phase, 'running');

        // 第 1 部進行中按停止，先放行前驗證只送了 1 部
        comp.wallJobStop();
        assert.equal(comp.wallJob?.phase, 'stopping');
        qf.resolveAt(0, 200, { success: true, extrafanart_written: 1 });
        await settle(jobP, qf, 1, 'stop jobP');
        assert.equal(qf.calls.length, 1);
        assert.equal(comp.wallJob, null);
        assert.match(comp.toasts.at(-1).msg, /showcase\.wall\.job_stopped/);
        assert.match(comp.toasts.at(-1).msg, /showcase\.wall\.stills_ok.*"count":1/);

        // 再按一次：已下好的第 1 部不得重送（即使牆上 works[0].sample_images 仍是空的）
        const jobP2 = comp.wallStillsBatch();
        assert.equal(qf.calls.length, 2);
        assert.equal(qf.calls[1].body.file_path, works[1].path);
        qf.resolveAt(1, 200, { success: true, extrafanart_written: 0, lookup: 'empty' });
        await flushTicks();
        qf.resolveAt(2, 200, { success: true, extrafanart_written: 0, lookup: 'empty' });
        await settle(jobP2, qf, 3, 'rerun jobP2');
        assert.equal(qf.calls.length, 3);
        assert.equal(qf.calls[2].body.file_path, works[2].path);
    } finally {
        qf.flushAll();
    }
}));

test('walljob_three_unreachable_halts_once', () => withEnv(async () => {
    const works = [1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => makeWork(i));
    const qf = makeQueueFetch();
    globalThis.fetch = qf;
    try {
        _setFilteredVideos(works);
        _setVideosReady(true);
        const comp = makeComp(works);
        assert.equal(comp.msEnter(), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 9);

        // 1: unreachable(1), 2: unreachable(2), 3: reason:'error'(reset=0，有卡沒落地打斷連三),
        // 4: unreachable(1), 5: multi(keep=1), 6: unknown(keep=1),
        // 7: unreachable(2), 8: unreachable(3) -> 連三自動停，9 不送
        const jobP = comp.wallStillsBatch();
        assert.equal(qf.calls.length, 1);
        qf.resolveAt(0, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        await flushTicks();
        qf.resolveAt(1, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        await flushTicks();
        qf.resolveAt(2, 200, { success: true, reason: 'error', extrafanart_written: 0 });
        await flushTicks();
        qf.resolveAt(3, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        await flushTicks();
        qf.resolveAt(4, 200, { success: false, error: 'multi_video_folder' });
        await flushTicks();
        qf.resolveAt(5, 200, { success: true, lookup: 'unknown', extrafanart_written: 0 });
        await flushTicks();
        qf.resolveAt(6, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        await flushTicks();
        assert.equal(comp.wallJob?.phase, 'running');
        qf.resolveAt(7, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        await settle(jobP, qf, 8, 'halt jobP');
        assert.equal(qf.calls.length, 8);
        assert.match(comp.toasts.at(-1).msg, /showcase\.wall\.stills_halted/);
        assert.equal(comp.toasts.at(-1).type, 'warning');

        // 停過一次後再按一次：連三不再自動停，會跑到底
        const works2 = [10, 11, 12, 13].map((i) => makeWork(i));
        _setFilteredVideos(works2);
        comp.paginatedVideos = works2;
        comp.filteredCount = works2.length;
        for (const k of Object.keys(comp.msMarks)) delete comp.msMarks[k];
        comp.msCount = 0;
        comp.msSelectAll();
        assert.equal(comp.msCount, 4);

        const jobP2 = comp.wallStillsBatch();
        for (let i = 0; i < 4; i++) {
            await flushTicks();
            const idx = 8 + i;
            qf.resolveAt(idx, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        }
        await settle(jobP2, qf, 12, 'after-halt jobP2');
        assert.equal(qf.calls.length, 12);
        assert.doesNotMatch(comp.toasts.at(-1).msg, /showcase\.wall\.stills_halted/);

        // msExit 後重新進入，自動停旗標重置，再次連三會停
        comp.msExit();
        assert.equal(comp.msActive, false);
        assert.equal(comp.msEnter(), true);
        comp.msSelectAll();
        const jobP3 = comp.wallStillsBatch();
        for (let i = 0; i < 3; i++) {
            await flushTicks();
            const idx = 12 + i;
            qf.resolveAt(idx, 200, { success: true, lookup: 'unreachable', extrafanart_written: 0 });
        }
        await settle(jobP3, qf, 15, 'after-exit jobP3');
        assert.equal(qf.calls.length, 15);
        assert.match(comp.toasts.at(-1).msg, /showcase\.wall\.stills_halted/);
    } finally {
        qf.flushAll();
    }
}));

test('walljob_over_100_waits_for_start', () => withEnv(async () => {
    const qf = makeQueueFetch();
    globalThis.fetch = qf;
    try {
        // 100 部不問，直接 running
        const works100 = Array.from({ length: 100 }, (_, i) => makeWork(i + 1));
        _setFilteredVideos(works100);
        _setVideosReady(true);
        const comp100 = makeComp(works100);
        assert.equal(comp100.msEnter(), true);
        comp100.msSelectAll();
        assert.equal(comp100.msActive, true);
        assert.equal(comp100.msCount, 100);
        const p100 = comp100.wallStillsBatch();
        assert.equal(comp100.wallJob?.phase, 'running');
        assert.equal(qf.calls.length, 1);
        comp100.wallJobStop();
        qf.resolveAt(0, 200, { success: true, extrafanart_written: 1 });
        await settle(p100, qf, 1, '100 works job');

        // 101 部先問，取消後 0 請求且勾選還在
        const callsBefore = qf.calls.length;
        const works101 = Array.from({ length: 101 }, (_, i) => makeWork(i + 1));
        _setFilteredVideos(works101);
        const comp101 = makeComp(works101);
        assert.equal(comp101.msEnter(), true);
        comp101.msSelectAll();
        assert.equal(comp101.msActive, true);
        assert.equal(comp101.msCount, 101);
        assert.equal(comp101.wallStillsBatch(), true);
        assert.equal(comp101.wallJob?.phase, 'confirm');
        assert.equal(qf.calls.length, callsBefore);

        comp101.wallJobCancel();
        assert.equal(comp101.wallJob, null);
        assert.equal(comp101.msActive, true);
        assert.equal(comp101.msCount, 101);
        assert.equal(qf.calls.length, callsBefore);

        // 再按一次 → confirm 啟動後才送
        assert.equal(comp101.wallStillsBatch(), true);
        assert.equal(comp101.wallJob?.phase, 'confirm');
        const pConfirm = comp101.wallJobConfirm();
        assert.equal(comp101.wallJob?.phase, 'running');
        assert.equal(qf.calls.length, callsBefore + 1);
        comp101.wallJobStop();
        qf.resolveAt(callsBefore, 200, { success: true, extrafanart_written: 1 });
        await settle(pConfirm, qf, callsBefore + 1, 'confirm job');
    } finally {
        qf.flushAll();
    }
}));

test('walljob_locked_marks_and_leaving', () => withEnv(async () => {
    const works = [makeWork(1), makeWork(2), makeWork(3)];
    const qf = makeQueueFetch();
    globalThis.fetch = qf;
    try {
        _setFilteredVideos(works);
        _setVideosReady(true);
        const comp = makeComp(works);
        assert.equal(comp.msEnter(), true);
        assert.equal(comp.msActive, true);
        comp.msToggleClick(works[0].path, false);
        comp.msToggleClick(works[1].path, false);
        assert.equal(comp.msCount, 2);

        const jobP = comp.wallStillsBatch();
        assert.equal(comp.wallJob?.phase, 'running');
        assert.equal(qf.calls.length, 1);

        // 點卡、本頁全選、msExit()、Esc 都改不了勾選與多選
        comp.wallSelectClickCapture(makeClick(works[0].path));
        comp.msEnter(works[2].path);
        comp.msSelectPage();
        comp.msExit();
        const escEvt = { key: 'Escape', isComposing: false, prevented: false, preventDefault() { this.prevented = true; } };
        assert.equal(comp.wallSelectKeydown(escEvt), true);
        assert.equal(escEvt.prevented, true);
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 2);
        assert.equal(comp._msAnchor, works[1].path);
        assert.equal(!!comp.msMarks[works[0].path], true);
        assert.equal(!!comp.msMarks[works[1].path], true);
        assert.equal(!!comp.msMarks[works[2].path], false);

        // 離頁確認選「留下」→ 回 false，照跑
        globalThis.confirm = () => false;
        assert.equal(comp.wallJobBeforeLeave(), false);
        assert.equal(comp.wallJob?.phase, 'running');
        assert.equal(comp.wallJobUnloadMessage(), 'showcase.wall.job_leave_warning');

        // 離頁確認選「離開」→ 回 true，轉 stopping，放行後不再送第 2 部
        globalThis.confirm = () => true;
        assert.equal(comp.wallJobBeforeLeave(), true);
        assert.equal(comp.wallJob?.phase, 'stopping');
        qf.resolveAt(0, 200, { success: true, extrafanart_written: 1 });
        await settle(jobP, qf, 1, 'leave confirm jobP');
        assert.equal(qf.calls.length, 1);

        // wallJobAbort() 也會停
        const jobP2 = comp.wallStillsBatch();
        assert.equal(qf.calls.length, 2);
        comp.wallJobAbort();
        assert.equal(comp.wallJob?.phase, 'stopping');
        qf.resolveAt(1, 200, { success: true, extrafanart_written: 1 });
        await settle(jobP2, qf, 2, 'abort jobP2');
        assert.equal(qf.calls.length, 2);
    } finally {
        qf.flushAll();
    }
}));

test('walljob_closing_stops_batch', () => withEnv(async () => {
    const works = [makeWork(1), makeWork(2), makeWork(3)];
    const qf = makeQueueFetch();
    globalThis.fetch = qf;
    try {
        _setFilteredVideos(works);
        _setVideosReady(true);
        const comp = makeComp(works);
        assert.equal(comp.msEnter(), true);
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 3);

        const jobP = comp.wallStillsBatch();
        assert.equal(qf.calls.length, 1);
        qf.resolveAt(0, 503, { reason: 'closing' });
        await settle(jobP, qf, 1, 'closing jobP');
        assert.equal(qf.calls.length, 1);
        assert.equal(comp.wallJob, null);
        assert.match(comp.toasts.at(-1).msg, /showcase\.wall\.job_closing/);
        assert.doesNotMatch(comp.toasts.at(-1).msg, /showcase\.wall\.stills_failed/);
        assert.equal(comp.toasts.at(-1).type, 'warning');
    } finally {
        qf.flushAll();
    }
}));
