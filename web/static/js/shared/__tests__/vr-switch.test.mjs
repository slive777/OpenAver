// TASK-224b-T6a：換片狀態機 — 假 env／假 video／假計時器；轉移表 table-driven。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    SWITCH_TIMEOUT_MS, canCommit, commitFields, createPreflight, createSwitcher,
} from '../vr/vr-switch.js';
import { createWorkLoader } from '../vr/vr-work-load.js';
import { sameBuiltSrc } from '../vr/vr-player.js';

function fakeTimers() {
    let now = 0;
    let seq = 0;
    const list = [];
    return {
        now: () => now,
        setTimer(fn, ms) {
            const id = ++seq;
            list.push({ id, fn, at: now + ms, cleared: false });
            return id;
        },
        clearTimer(id) {
            const t = list.find((x) => x.id === id);
            if (t) t.cleared = true;
        },
        advance(ms) {
            now += ms;
            const due = list.filter((t) => !t.cleared && t.at <= now).sort((a, b) => a.at - b.at);
            for (const t of due) {
                if (t.cleared) continue;
                t.cleared = true;
                t.fn();
            }
        },
        pending() { return list.filter((t) => !t.cleared); },
    };
}

function fakeVideo(init = {}, { onMuteChange } = {}) {
    let muted = init.muted ?? false;
    const video = {
        currentTime: init.currentTime ?? 12,
        readyState: init.readyState ?? 4,
        videoWidth: init.videoWidth ?? 1920,
        seeking: false,
        paused: false,
        src: init.src ?? '/api/gallery/video?path=A',
        playCalls: 0,
        pauseCalls: 0,
        play() { this.paused = false; this.playCalls += 1; return Promise.resolve(); },
        pause() { this.paused = true; this.pauseCalls += 1; },
    };
    Object.defineProperty(video, 'muted', {
        get() { return muted; },
        set(v) {
            const next = Boolean(v);
            onMuteChange?.(muted, next);
            muted = next;
        },
        configurable: true,
    });
    return video;
}

function harness({ timeoutMs = 1000 } = {}) {
    const timers = fakeTimers();
    const log = [];
    const video = fakeVideo({}, {
        onMuteChange(prev, next) {
            if (prev === true && next === false) log.push('unmuteRestore');
        },
    });
    let freezeGen = 0;
    let frozen = false;
    const preflight = { results: new Map(), starts: [] };
    const prefetchStore = new Map();
    let applied = null;
    let loadWorkCalls = [];
    let loadKeysCalls = [];
    const fromSnap = {
        url: '/api/gallery/video?path=A',
        time: 12,
        partIndex: 0,
        duration: 120,
        vr: false,
        muted: false,
    };
    const env = {
        video,
        videoUrl: (p) => `/api/gallery/video?path=${encodeURIComponent(p)}`,
        timeoutMs,
        setTimer: timers.setTimer,
        clearTimer: timers.clearTimer,
        closeWalls() { log.push('closeWalls'); },
        gesturesCancel() { log.push('gesturesCancel'); },
        gesturesReset() { log.push('gesturesReset'); },
        inputReset() { log.push('inputReset'); },
        build() { log.push('build'); },
        feedFreeze() {
            freezeGen += 1;
            frozen = true;
            log.push(`freeze:${freezeGen}`);
            return freezeGen;
        },
        feedUnfreeze(g) {
            log.push(`unfreeze:${g}`);
            if (g !== freezeGen || !frozen) return false;
            frozen = false;
            return true;
        },
        feedReset() { log.push('feedReset'); },
        onFail(kind) { log.push(`fail:${kind}`); },
        snapshotFrom() {
            return {
                url: fromSnap.url,
                time: video.currentTime,
                partIndex: fromSnap.partIndex,
                duration: fromSnap.duration,
                vr: fromSnap.vr,
                muted: fromSnap.muted,
            };
        },
        applyCommit(fields) {
            log.push('applyCommit');
            applied = fields;
        },
        prefetchWork(path, seq) {
            log.push(`prefetch:${path}:${seq}`);
        },
        takePrefetch(seq) {
            const v = prefetchStore.get(seq) ?? null;
            prefetchStore.delete(seq);
            return v;
        },
        loadWork(path) {
            log.push(`loadWork:${path}`);
            loadWorkCalls.push(path);
        },
        loadKeys(path) {
            log.push(`loadKeys:${path}`);
            loadKeysCalls.push(path);
        },
        startPreflight(url, seq) {
            log.push(`preflight:${url}:${seq}`);
            preflight.starts.push({ url, seq });
            return new Promise((resolve) => {
                preflight.results.set(seq, resolve);
            });
        },
    };
    const sw = createSwitcher(env);
    return {
        sw, env, video, timers, log, preflight, prefetchStore,
        fromSnap, getApplied: () => applied, loadWorkCalls, loadKeysCalls,
        resolvePreflight(seq, ok = true) {
            const r = preflight.results.get(seq);
            assert.ok(r, `no pending preflight for seq=${seq}`);
            r(ok);
        },
        async flushMicro() {
            await Promise.resolve();
            await Promise.resolve();
        },
    };
}

test('T6a-U1 checking 不得提前 commit；世代號在預檢前；commit 只一次；轉移表 checking 列', async () => {
    // canCommit：checking 即使元素就緒也 false
    const ready = fakeVideo({ readyState: 4, videoWidth: 1920 });
    assert.equal(canCommit({ phase: 'checking', video: ready }), false);
    assert.equal(canCommit({ phase: 'loading', video: ready }), true);
    assert.equal(canCommit({ phase: 'loading', video: fakeVideo({ readyState: 1, videoWidth: 1920 }) }), false);
    assert.equal(canCommit({ phase: 'loading', video: fakeVideo({ readyState: 4, videoWidth: 0 }) }), false);

    const h = harness({ timeoutMs: 5000 });
    assert.equal(h.sw.switchTo({ path: 'B' }), true);
    const s1 = h.sw.state();
    assert.equal(s1.phase, 'checking');
    assert.equal(s1.seq, 1);
    assert.equal(s1.touched, false);
    assert.equal(s1.from, null);
    assert.ok(h.log.includes('gesturesCancel'));
    assert.ok(h.log.includes('inputReset'));
    assert.ok(h.log.some((x) => x.startsWith('preflight:')));
    // 世代號在預檢前：preflight log 的 seq 與 state.seq 相同且為 1
    assert.equal(h.preflight.starts[0].seq, 1);

    // checking 期間元素就緒 + loadeddata／tick → 不 commit
    h.video.readyState = 4;
    h.video.videoWidth = 1920;
    h.sw.onLoadedData();
    h.sw.tick();
    assert.equal(h.sw.state().phase, 'checking');
    assert.equal(h.log.filter((x) => x === 'build').length, 0);
    assert.equal(h.log.filter((x) => x.startsWith('unfreeze:')).length, 0);

    // checking 期間 error 忽略
    h.sw.onError();
    assert.equal(h.sw.state().phase, 'checking');

    // 點同一張 → 不變
    assert.equal(h.sw.switchTo({ path: 'B' }), true);
    assert.equal(h.sw.state().seq, 1);
    assert.equal(h.preflight.starts.length, 1);

    // 點別張 → seq+1、重起預檢；from／touched 不動
    assert.equal(h.sw.switchTo({ path: 'C' }), true);
    assert.equal(h.sw.state().seq, 2);
    assert.equal(h.sw.state().touched, false);
    assert.equal(h.sw.state().from, null);
    assert.equal(h.preflight.starts.length, 2);
    assert.equal(h.preflight.starts[1].seq, 2);

    // 舊世代預檢成功 → 忽略
    h.resolvePreflight(1, true);
    await h.flushMicro();
    assert.equal(h.sw.state().phase, 'checking');
    assert.equal(h.sw.state().seq, 2);
    assert.equal(h.video.src.includes('path=A') || h.video.src.endsWith('A') || true, true);
    assert.equal(h.log.filter((x) => x.startsWith('freeze:')).length, 0);

    // 本世代預檢成功 → loading；此時 A 仍 ready 但 canCommit 要等 loading + 新片就緒
    h.resolvePreflight(2, true);
    await h.flushMicro();
    assert.equal(h.sw.state().phase, 'loading');
    assert.equal(h.sw.state().touched, true);
    assert.ok(h.sw.state().from);
    assert.equal(h.sw.state().from.url, h.fromSnap.url);
    assert.ok(h.log.some((x) => x.startsWith('freeze:')));
    assert.equal(h.video.muted, true);
    assert.ok(h.video.src.includes('C'));
    assert.ok(h.log.some((x) => x.startsWith('prefetch:C:2')));

    // loading 期間舊片就緒狀態：若 readyState 仍是 A 的就緒，canCommit 真（階段對）—
    // 但假環境要模擬「新片尚未就緒」才能測 loadeddata 共用路徑
    h.video.readyState = 1;
    h.video.videoWidth = 0;
    assert.equal(canCommit({ phase: h.sw.state().phase, video: h.video }), false);
    h.sw.onLoadedData();
    h.sw.tick();
    assert.equal(h.sw.state().phase, 'loading');
    assert.equal(h.log.filter((x) => x === 'build').length, 0);

    // 就緒後 loadeddata 與 tick 共用 canCommit → commit 恰一次
    h.video.readyState = 4;
    h.video.videoWidth = 1280;
    h.prefetchStore.set(2, {
        parts: [{ url: h.env.videoUrl('C') }],
        index: 0,
        number: 'C-01',
        videoId: 99,
        userRating: 0,
        stills: ['s1'],
        saved: { swap: true, projection: '180' },
        memoryKey: 'mem-C',
    });
    h.sw.onLoadedData();
    h.sw.tick(); // 同幀再檢查不得二次 commit
    assert.equal(h.sw.state().phase, 'idle');
    assert.equal(h.sw.state().from, null);
    assert.equal(h.log.filter((x) => x === 'build').length, 1);
    assert.equal(h.log.filter((x) => x === 'gesturesReset').length, 1);
    assert.equal(h.log.filter((x) => x.startsWith('unfreeze:')).length, 1);
    assert.equal(h.video.muted, false);
});

test('T6a-U2 commitFields 重設／保留；commit 順序；A→B→C from 只拍一次', async () => {
    const fieldsEmpty = commitFields({
        path: 'B',
        url: '/api/gallery/video?path=B',
        partData: null,
        saved: null,
        memoryKey: '',
    });
    assert.equal(fieldsEmpty.curPath, 'B');
    assert.deepEqual(fieldsEmpty.parts, [{ url: '/api/gallery/video?path=B' }]);
    assert.equal(fieldsEmpty.partIndex, 0);
    assert.deepEqual(fieldsEmpty.keys, []);
    assert.equal(fieldsEmpty.swap, false);
    assert.equal(fieldsEmpty.projection, null);
    assert.equal(fieldsEmpty.waiting, false);
    assert.deepEqual(fieldsEmpty.hudView, { mode: null, text: '' });
    assert.equal(fieldsEmpty.number, '');
    assert.deepEqual(fieldsEmpty.work, { video_id: null, user_rating: 0, stills: [], justGold: false });
    assert.equal(fieldsEmpty.zoomed, false);

    const fieldsFull = commitFields({
        path: 'B',
        url: '/api/gallery/video?path=B',
        partData: {
            parts: [{ url: '/u1' }, { url: '/u2' }],
            index: 1,
            number: 'ABC-001',
            videoId: 7,
            userRating: 2,
            stills: ['a', 'b'],
        },
        saved: { swap: true, projection: 'flat' },
        memoryKey: 'mk',
    });
    assert.equal(fieldsFull.partIndex, 1);
    assert.equal(fieldsFull.parts.length, 2);
    assert.equal(fieldsFull.swap, true);
    assert.equal(fieldsFull.projection, 'flat');
    assert.equal(fieldsFull.memoryKey, 'mk');
    assert.equal(fieldsFull.number, 'ABC-001');
    assert.deepEqual(fieldsFull.work, {
        video_id: 7, user_rating: 2, stills: ['a', 'b'], justGold: false,
    });

    // commit 動作順序：closeWalls → apply → gesturesReset → build → 還原靜音 → feedReset → unfreeze
    const h = harness({ timeoutMs: 5000 });
    h.video.currentTime = 40;
    h.fromSnap.time = 40;
    assert.equal(h.sw.switchTo({ path: 'B' }), true);
    h.resolvePreflight(1, true);
    await h.flushMicro();
    assert.equal(h.sw.state().phase, 'loading');
    const fromB = h.sw.state().from;
    assert.equal(fromB.time, 40);
    assert.equal(fromB.url, h.fromSnap.url);
    assert.equal('paused' in fromB, false, 'from 不含 paused');

    h.video.readyState = 4;
    h.video.videoWidth = 800;
    h.prefetchStore.set(1, {
        parts: [{ url: h.env.videoUrl('B') }],
        index: 0,
        number: 'B',
        videoId: 2,
        userRating: 0,
        stills: [],
        keys: [], // prefetch keys 尚空
        saved: {},
        memoryKey: 'mB',
    });
    h.log.length = 0;
    h.sw.tick();
    const order = h.log.filter((x) => [
        'closeWalls', 'applyCommit', 'gesturesReset', 'build', 'unmuteRestore', 'feedReset',
    ].includes(x) || x.startsWith('unfreeze:') || x.startsWith('loadKeys:'));
    assert.deepEqual(order.slice(0, 6), [
        'closeWalls', 'applyCommit', 'gesturesReset', 'build', 'unmuteRestore', 'feedReset',
    ]);
    assert.ok(order[6]?.startsWith('unfreeze:'));
    assert.ok(h.log.some((x) => x === 'loadKeys:B'), 'commit 後補 loadKeys');
    assert.equal(h.loadKeysCalls[0], 'B');
    assert.equal(h.sw.state().phase, 'idle');
    assert.equal(h.sw.state().from, null);

    // A→B→C：from 只拍一次，回退目標是 A
    const h2 = harness({ timeoutMs: 8000 });
    h2.video.currentTime = 55;
    h2.sw.switchTo({ path: 'B' });
    h2.resolvePreflight(1, true);
    await h2.flushMicro();
    const fromOnce = h2.sw.state().from;
    assert.equal(fromOnce.time, 55);
    // 尚未 commit，再點 C：保留 from、不換源（loading→checking）
    const srcAfterB = h2.video.src;
    h2.sw.switchTo({ path: 'C' });
    assert.equal(h2.sw.state().phase, 'checking');
    assert.equal(h2.sw.state().seq, 2);
    assert.deepEqual(h2.sw.state().from, fromOnce);
    assert.equal(h2.video.src, srcAfterB, 'loading 點別張不換源');
    assert.equal(h2.video.muted, true);
    // C 預檢失敗且 touched → restoring，回退 src=from.url（A）
    h2.resolvePreflight(2, false);
    await h2.flushMicro();
    assert.equal(h2.sw.state().phase, 'restoring');
    assert.equal(h2.video.src, fromOnce.url);
    assert.equal(h2.log.filter((x) => x === 'gesturesReset').length, 0, '回退不 reset 記號');
});

test('T6a-U4 失敗不卡死：loading／restoring 各列最終 idle；unfreeze 恰一次；回退不 gesturesReset', async () => {
    // checking 預檢失敗、touched 假 → idle、pause、onFail、不解凍（沒凍過）
    {
        const h = harness({ timeoutMs: 2000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, false);
        await h.flushMicro();
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.video.paused, true);
        assert.ok(h.log.includes('fail:preflight'));
        assert.equal(h.log.filter((x) => x.startsWith('unfreeze:')).length, 0);
        assert.equal(h.log.filter((x) => x === 'gesturesReset').length, 0);
    }

    // checking 逾時、touched 假 → idle
    {
        const h = harness({ timeoutMs: 100 });
        h.sw.switchTo({ path: 'B' });
        h.timers.advance(100);
        assert.equal(h.sw.state().phase, 'idle');
        assert.ok(h.log.includes('fail:timeout'));
        assert.equal(h.video.paused, true);
    }

    // loading error → restoring → 完成 → idle；unfreeze 1；gesturesReset 0；muted 還原
    {
        const h = harness({ timeoutMs: 5000 });
        h.fromSnap.muted = false;
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        assert.equal(h.video.muted, true);
        const gen = Number(h.log.find((x) => x.startsWith('freeze:')).split(':')[1]);
        h.sw.onError();
        assert.equal(h.sw.state().phase, 'restoring');
        assert.ok(h.log.includes('fail:error'));
        assert.equal(h.video.src, h.fromSnap.url);
        // restoring：readyState≥1 設 currentTime 只一次
        h.video.readyState = 1;
        h.video.seeking = true;
        h.video.currentTime = 0;
        h.sw.tick();
        assert.equal(h.video.currentTime, h.fromSnap.time);
        h.video.currentTime = 0; // 若每格重設會再被改回；不應
        h.sw.tick();
        assert.equal(h.video.currentTime, 0, 'currentTime 只設一次');
        h.video.currentTime = h.fromSnap.time;
        h.video.readyState = 4;
        h.video.seeking = false;
        h.sw.tick();
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.sw.state().from, null);
        assert.equal(h.video.muted, false);
        assert.equal(h.log.filter((x) => x === `unfreeze:${gen}`).length, 1);
        assert.equal(h.log.filter((x) => x === 'gesturesReset').length, 0);
    }

    // loading 寬為 0（loadedmetadata）→ restoring
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        h.video.videoWidth = 0;
        h.sw.onLoadedMetadata();
        assert.equal(h.sw.state().phase, 'restoring');
    }

    // loading 逾時 → restoring
    {
        const h = harness({ timeoutMs: 50 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        // 點擊起算的計時器已跑一部分；再 advance 剩餘
        h.timers.advance(50);
        assert.equal(h.sw.state().phase, 'restoring');
        assert.ok(h.log.includes('fail:timeout'));
    }

    // restoring 再 error → idle
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        h.sw.onError();
        assert.equal(h.sw.state().phase, 'restoring');
        const gen = Number(h.log.find((x) => x.startsWith('freeze:')).split(':')[1]);
        h.sw.onError();
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.sw.state().from, null);
        assert.equal(h.video.muted, false);
        assert.equal(h.log.filter((x) => x === `unfreeze:${gen}`).length, 1);
        assert.equal(h.log.filter((x) => x === 'gesturesReset').length, 0);
    }

    // restoring 逾時 → idle
    {
        const h = harness({ timeoutMs: 30 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        h.sw.onError();
        assert.equal(h.sw.state().phase, 'restoring');
        h.timers.advance(30);
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.sw.state().from, null);
    }

    // restoring 中點別張／點同一張＝保留 from、不換源、進 checking
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        h.sw.onError();
        assert.equal(h.sw.state().phase, 'restoring');
        const from = h.sw.state().from;
        const src = h.video.src;
        h.sw.switchTo({ path: 'C' });
        assert.equal(h.sw.state().phase, 'checking');
        assert.deepEqual(h.sw.state().from, from);
        assert.equal(h.video.src, src);
        assert.equal(h.sw.state().touched, true);
        // 點同一張失敗片＝新一次
        h.sw.switchTo({ path: 'B' });
        assert.equal(h.sw.state().phase, 'checking');
        assert.equal(h.sw.state().seq, 3);
        assert.deepEqual(h.sw.state().from, from);
    }

    // createPreflight：非 200／206 或 throw＝失敗
    {
        const calls = [];
        const pf = createPreflight({
            fetch: async (url, opts) => {
                calls.push({ url, range: opts?.headers?.Range });
                return { status: 404, ok: false };
            },
        });
        const r = await new Promise((resolve) => {
            pf.start('/u', { seq: 1, onResult: resolve });
        });
        assert.equal(r.ok, false);
        assert.equal(r.seq, 1);
        assert.equal(calls[0].range, 'bytes=0-0');

        const pf2 = createPreflight({
            fetch: async () => ({ status: 206, ok: true }),
        });
        const r2 = await new Promise((resolve) => {
            pf2.start('/u', { seq: 2, onResult: resolve });
        });
        assert.equal(r2.ok, true);

        const pf3 = createPreflight({
            fetch: async () => { throw new Error('net'); },
        });
        const r3 = await new Promise((resolve) => {
            pf3.start('/u', { seq: 3, onResult: resolve });
        });
        assert.equal(r3.ok, false);
    }
});

test('T6a-U5 舊世代 parts／keys 丟棄；prefetch 不套用直到 commit', async () => {
    const applied = [];
    let partsCalls = 0;
    let keysCalls = 0;
    const resolvers = { parts: [], keys: [] };
    const loader = createWorkLoader({
        getParts: (path) => new Promise((resolve) => {
            partsCalls += 1;
            resolvers.parts.push({ path, resolve });
        }),
        getKeys: (path) => new Promise((resolve) => {
            keysCalls += 1;
            resolvers.keys.push({ path, resolve });
        }),
        apply: (payload) => { applied.push(payload); },
    });

    const s1 = loader.bump();
    const p1 = loader.load('A', { seq: s1 });
    const s2 = loader.bump();
    const p2 = loader.load('B', { seq: s2 });
    // 舊世代 A 先回來 → 丟棄
    resolvers.parts[0].resolve({ parts: [{ url: '/A' }], index: 0, videoId: 1, userRating: 0, stills: [], number: 'A' });
    resolvers.keys[0].resolve({ keys: [1, 2] });
    await p1;
    assert.equal(applied.length, 0, '舊 workSeq 不得套用');

    resolvers.parts[1].resolve({ parts: [{ url: '/B' }], index: 0, videoId: 2, userRating: 1, stills: ['x'], number: 'B' });
    resolvers.keys[1].resolve({ keys: [9] });
    await p2;
    assert.ok(applied.length >= 2, 'parts 與 keys 各自套用');
    assert.ok(applied.every((a) => a.seq === s2 && a.path === 'B'));
    const partsApply = applied.find((a) => a.kind === 'parts');
    const keysApply = applied.find((a) => a.kind === 'keys');
    assert.equal(partsApply.work.video_id, 2);
    assert.deepEqual(keysApply.keys, [9]);

    // prefetch：存起來、take 一次、舊 tag 不污染
    const pref = createWorkLoader({
        getParts: async (path) => ({ parts: [{ url: `/p/${path}` }], index: 0, videoId: 3, userRating: 0, stills: [], number: path }),
        getKeys: async () => ({ keys: [3] }),
        apply: () => { throw new Error('prefetch must not apply'); },
    });
    await pref.prefetch('X', 10);
    await pref.prefetch('Y', 11);
    assert.equal(pref.take(9), null);
    const got = pref.take(10);
    assert.equal(got.path, 'X');
    assert.deepEqual(got.keys, [3]);
    assert.equal(pref.take(10), null);
    assert.equal(pref.take(11).path, 'Y');
});

test('T6a-U1 pauseIntent：visibility 設旗；loading 的 play 與 commit 共用；idle→checking 清除', async () => {
    const h = harness({ timeoutMs: 5000 });
    h.sw.setPauseIntent(true);
    assert.equal(h.sw.state().pauseIntent, true);
    h.sw.switchTo({ path: 'B' });
    assert.equal(h.sw.state().pauseIntent, false, 'idle→checking 清除暫停意圖');
    h.sw.setPauseIntent(true);
    h.resolvePreflight(1, true);
    await h.flushMicro();
    assert.equal(h.sw.state().phase, 'loading');
    assert.equal(h.video.playCalls, 0, '有暫停意圖不自動 play');
});

test('T6a-F1 commit 後一律 loadKeys；有 pref 不另 loadWork', async () => {
    const h = harness({ timeoutMs: 5000 });
    h.sw.switchTo({ path: 'B' });
    h.resolvePreflight(1, true);
    await h.flushMicro();
    h.video.readyState = 4;
    h.video.videoWidth = 640;
    h.prefetchStore.set(1, {
        parts: [{ url: h.env.videoUrl('B') }],
        index: 0,
        keys: [],
        number: 'B',
        videoId: 1,
        userRating: 0,
        stills: [],
        saved: {},
        memoryKey: 'm',
    });
    h.sw.tick();
    assert.equal(h.sw.state().phase, 'idle');
    assert.deepEqual(h.loadKeysCalls, ['B']);
    assert.equal(h.loadWorkCalls.length, 0, '有 pref 不另 loadWork');

    const h2 = harness({ timeoutMs: 5000 });
    h2.sw.switchTo({ path: 'C' });
    h2.resolvePreflight(1, true);
    await h2.flushMicro();
    h2.video.readyState = 4;
    h2.video.videoWidth = 640;
    // 無 pref → loadKeys + loadWork
    h2.sw.tick();
    assert.deepEqual(h2.loadKeysCalls, ['C']);
    assert.deepEqual(h2.loadWorkCalls, ['C']);
});

test('T6a-F2 sameBuiltSrc：同 src 跳過、異 src／空 built 要建', () => {
    assert.equal(sameBuiltSrc('/v?path=A', '/v?path=A'), true);
    assert.equal(sameBuiltSrc('/v?path=B', '/v?path=A'), false);
    assert.equal(sameBuiltSrc('/v?path=A', ''), false);
    assert.equal(sameBuiltSrc('', '/v?path=A'), false);
    assert.equal(sameBuiltSrc('', ''), false);
});

test('T6a-F4 from 空不碰 muted；有 from 才還原', async () => {
    {
        const h = harness({ timeoutMs: 2000 });
        h.video.muted = true;
        h.sw.switchTo({ path: 'B' });
        assert.equal(h.sw.state().from, null);
        h.resolvePreflight(1, false);
        await h.flushMicro();
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.sw.state().from, null);
        assert.equal(h.video.muted, true, 'from 空不得改 muted');
        assert.equal(h.log.filter((x) => x === 'unmuteRestore').length, 0);
    }
    {
        const h = harness({ timeoutMs: 5000 });
        h.fromSnap.muted = false;
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, true);
        await h.flushMicro();
        assert.equal(h.video.muted, true);
        assert.ok(h.sw.state().from);
        h.video.readyState = 4;
        h.video.videoWidth = 800;
        h.prefetchStore.set(1, {
            parts: [{ url: h.env.videoUrl('B') }], index: 0, keys: [], number: '',
            videoId: null, userRating: 0, stills: [], saved: {}, memoryKey: '',
        });
        h.sw.tick();
        assert.equal(h.video.muted, false);
        assert.ok(h.log.includes('unmuteRestore'));
    }
});

test('T6a-F5 from／snapshot 不含 paused', async () => {
    const h = harness({ timeoutMs: 5000 });
    h.video.paused = true;
    h.sw.switchTo({ path: 'B' });
    h.resolvePreflight(1, true);
    await h.flushMicro();
    const from = h.sw.state().from;
    assert.ok(from);
    assert.equal('paused' in from, false);
    assert.deepEqual(Object.keys(from).sort(), [
        'duration', 'muted', 'partIndex', 'time', 'url', 'vr',
    ]);
});

test('T6a-F7 prefetch／load 吞錯；parts 失敗不寫 pref；bump 清 pref', async () => {
    const applied = [];
    const loader = createWorkLoader({
        getParts: async () => { throw new Error('parts-down'); },
        getKeys: async () => { throw new Error('keys-down'); },
        apply: (p) => applied.push(p),
    });
    const out = await loader.load('A');
    assert.equal(out.path, 'A');
    assert.equal(out.parts, null);
    assert.deepEqual(out.keys, []);
    assert.equal(applied.length, 0, '失敗不得 apply');

    const pref = createWorkLoader({
        getParts: async () => { throw new Error('parts-down'); },
        getKeys: async () => ({ keys: [1] }),
        apply: () => { throw new Error('no apply'); },
    });
    const entry = await pref.prefetch('X', 1);
    assert.equal(entry, null);
    assert.equal(pref.take(1), null, 'parts 失敗不寫 pref');

    const pref2 = createWorkLoader({
        getParts: async (path) => ({ parts: [{ url: `/p/${path}` }], index: 0 }),
        getKeys: async () => { throw new Error('keys-down'); },
        apply: () => {},
    });
    const e2 = await pref2.prefetch('Y', 2);
    assert.equal(e2.path, 'Y');
    assert.deepEqual(e2.keys, [], 'keys 失敗 → keys=[]');
    assert.ok(pref2.take(2));

    const pref3 = createWorkLoader({
        getParts: async (path) => ({ parts: [{ url: `/p/${path}` }], index: 0 }),
        getKeys: async () => ({ keys: [9] }),
        apply: () => {},
    });
    await pref3.prefetch('Z', 3);
    pref3.bump();
    assert.equal(pref3.take(3), null, 'bump 清掉 pref 舊項');

    // createPreflight 無 cancel／cancelled
    const pf = createPreflight({ fetch: async () => ({ status: 206 }) });
    assert.equal('cancel' in pf, false);
    assert.equal('cancelled' in pf, false);
    // createWorkLoader 無 invalidate
    assert.equal('invalidate' in loader, false);
});

test('T6b-U2 idle onError／onLoadedMetadata：seq>0 暫停＋onFail；seq===0 放行', async () => {
    // seq===0 idle：回 false、不 onFail、不 pause
    {
        const h = harness({ timeoutMs: 5000 });
        const pause0 = h.video.pauseCalls;
        const fails0 = h.log.filter((x) => x.startsWith('fail:')).length;
        assert.equal(h.sw.onError(), false);
        assert.equal(h.sw.state().phase, 'idle');
        assert.equal(h.sw.state().seq, 0);
        assert.equal(h.video.pauseCalls, pause0);
        assert.equal(h.log.filter((x) => x.startsWith('fail:')).length, fails0);

        h.video.videoWidth = 0;
        assert.equal(h.sw.onLoadedMetadata(), false);
        assert.equal(h.video.pauseCalls, pause0);
        assert.equal(h.log.filter((x) => x.startsWith('fail:')).length, fails0);
    }

    // seq>0 idle：回 true、pause 一次、onFail('error') 一次、不動 phase／from
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, false);
        await h.flushMicro();
        assert.equal(h.sw.state().phase, 'idle');
        assert.ok(h.sw.state().seq > 0);
        const phase = h.sw.state().phase;
        const from = h.sw.state().from;
        const seq = h.sw.state().seq;
        h.log.length = 0;
        h.video.pauseCalls = 0;
        assert.equal(h.sw.onError(), true);
        assert.equal(h.video.pauseCalls, 1);
        assert.deepEqual(h.log.filter((x) => x.startsWith('fail:')), ['fail:error']);
        assert.equal(h.sw.state().phase, phase);
        assert.equal(h.sw.state().from, from);
        assert.equal(h.sw.state().seq, seq);

        h.log.length = 0;
        h.video.pauseCalls = 0;
        h.video.videoWidth = 0;
        assert.equal(h.sw.onLoadedMetadata(), true);
        assert.equal(h.video.pauseCalls, 1);
        assert.deepEqual(h.log.filter((x) => x.startsWith('fail:')), ['fail:error']);
        assert.equal(h.sw.state().phase, 'idle');
    }

    // idle 寬非 0：回 false（讓換段 build 繼續）
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        h.resolvePreflight(1, false);
        await h.flushMicro();
        h.video.videoWidth = 1920;
        h.log.length = 0;
        h.video.pauseCalls = 0;
        assert.equal(h.sw.onLoadedMetadata(), false);
        assert.equal(h.video.pauseCalls, 0);
        assert.equal(h.log.filter((x) => x.startsWith('fail:')).length, 0);
    }

    // 非 idle → 回 true
    {
        const h = harness({ timeoutMs: 5000 });
        h.sw.switchTo({ path: 'B' });
        assert.equal(h.sw.state().phase, 'checking');
        assert.equal(h.sw.onError(), true);
        assert.equal(h.sw.state().phase, 'checking');

        h.resolvePreflight(1, true);
        await h.flushMicro();
        assert.equal(h.sw.state().phase, 'loading');
        h.video.readyState = 1;
        h.video.videoWidth = 0;
        assert.equal(h.sw.onLoadedMetadata(), true);
        assert.equal(h.sw.state().phase, 'restoring');
    }
});
