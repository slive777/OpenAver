// TASK-233b-T8: 批次精選＋復原、按鈕字跟隨星數、復原中斷只送剩下的

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key);
globalThis.document = {
    documentElement: { clientWidth: 1280, clientHeight: 800 },
    querySelector() { return null; },
    querySelectorAll() { return { length: 0 }; },
    addEventListener() {},
    body: {
        classList: {
            remove() {},
            add() {},
            contains() { return false; },
        },
    },
};

const IMPORTMAP = {
    '@/settings/': 'pages/settings/',
    '@/shared/': 'shared/',
    '@/components/': 'components/',
    '@/search/': 'pages/search/',
    '@/showcase/': 'pages/showcase/',
    '@/scanner/': 'pages/scanner/',
};
const STATIC_JS_ROOT = pathToFileURL(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/',
).href;

const loaderCode = `
const IMPORTMAP = ${JSON.stringify(IMPORTMAP)};
const STATIC_JS_ROOT = ${JSON.stringify(STATIC_JS_ROOT)};
export async function resolve(specifier, context, nextResolve) {
    for (const [prefix, rel] of Object.entries(IMPORTMAP)) {
        if (specifier.startsWith(prefix)) {
            return nextResolve(STATIC_JS_ROOT + rel + specifier.slice(prefix.length), context);
        }
    }
    if (specifier.startsWith('@/')) {
        return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    }
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const {
    _allVideos,
    _filteredVideos,
    _videosReady,
    _setFilteredVideos,
    _setVideosReady,
} = await import('@/showcase/state-base.js');
const { statePickTier } = await import('../state-pick-tier.js');
const { stateWallActions } = await import('../state-wall-actions.js');
const { stateWallSelect } = await import('../state-wall-select.js');
const { stateWallJob } = await import('../state-wall-job.js');
const { stateWallMenu } = await import('../state-wall-menu.js');
const { stateLightbox } = await import('../state-lightbox.js');

async function flushMicrotasks() {
    for (let i = 0; i < 3; i++) {
        await new Promise((r) => setImmediate(r));
    }
}

function createFetchQueue() {
    const requests = [];
    const waiters = [];
    function flushWaiters() {
        while (waiters.length > 0 && requests.length >= waiters[0].count) {
            waiters.shift().resolve();
        }
    }
    function fetchImpl(url, opts = {}) {
        const body = opts.body ? JSON.parse(opts.body) : null;
        return new Promise((resolve, reject) => {
            const entry = {
                url,
                body,
                settled: false,
                respond(resp) {
                    if (entry.settled) return;
                    entry.settled = true;
                    resolve(resp);
                },
                respondOk(failPaths = []) {
                    const failSet = new Set(failPaths);
                    const paths = body?.paths || [];
                    const results = paths.map((p) => ({ ok: !failSet.has(p) }));
                    const affected_paths = paths.filter((p) => !failSet.has(p));
                    entry.respond({
                        ok: true,
                        status: 200,
                        json: async () => ({
                            success: true,
                            results,
                            affected_paths,
                        }),
                    });
                },
                respondFail(status = 500) {
                    entry.respond({
                        ok: false,
                        status,
                        json: async () => ({ success: false }),
                    });
                },
                reject(err) {
                    if (entry.settled) return;
                    entry.settled = true;
                    reject(err);
                },
            };
            requests.push(entry);
            flushWaiters();
        });
    }
    function waitFor(count, timeoutMs = 500) {
        if (requests.length >= count) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const timer = setTimeout(() => {
                const idx = waiters.findIndex((w) => w.timer === timer);
                if (idx >= 0) waiters.splice(idx, 1);
                reject(new assert.AssertionError({
                    message: `Expected ${count} fetch request(s), got ${requests.length}`,
                    actual: requests.length,
                    expected: count,
                }));
            }, timeoutMs);
            waiters.push({
                count,
                timer,
                resolve: () => {
                    clearTimeout(timer);
                    resolve();
                },
            });
        });
    }
    function releaseAll() {
        let count = 0;
        for (const req of requests) {
            if (!req.settled) {
                req.respondOk();
                count += 1;
            }
        }
        return count;
    }
    async function drain(maxRounds = 20) {
        for (let i = 0; i < maxRounds; i++) {
            const released = releaseAll();
            await flushMicrotasks();
            if (released === 0 && requests.every((req) => req.settled)) return;
        }
    }
    return { requests, fetchImpl, waitFor, releaseAll, drain };
}

function makeComp(works, { stale = false } = {}) {
    const prevAll = _allVideos.slice();
    const prevFiltered = _filteredVideos.slice();
    const prevReady = _videosReady;
    const prevT = globalThis.window.t;
    const prevFetch = globalThis.fetch;

    globalThis.window.t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key);
    _allVideos.length = 0;
    for (const w of works) _allVideos.push(w);
    _setFilteredVideos(works);
    _setVideosReady(true);

    const toasts = [];
    let refilterCount = 0;
    let wallStale = stale;

    const comp = {
        ...stateLightbox(),
        ...statePickTier(),
        ...stateWallActions(),
        ...stateWallSelect(),
        ...stateWallJob(),
        ...stateWallMenu(),
        lightboxOpen: false,
        search: '',
        _appliedSearch: '',
        _heroCardReconcilePending: false,
        showFavoriteActresses: false,
        paginatedVideos: works.slice(0, 50),
        filteredCount: works.length,
        currentLightboxVideo: null,
        _pickInFlight: {},
        _fetchSamplesFailed: {},
        _fetchSamplesLoading: false,
        _pickHasInFlight() {
            return Object.values(this._pickInFlight).some(Boolean);
        },
        _pickFilterStale() { return false; },
        _wallSetStale() { return wallStale; },
        setWallStale(v) { wallStale = v; },
        applyFilterAndSort() { refilterCount += 1; },
        refreshVideoData: async () => {},
        showToast(msg, type, duration, action) {
            toasts.push({ msg, type, duration, action });
        },
        $nextTick() {},
    };

    function restore() {
        _allVideos.length = 0;
        for (const w of prevAll) _allVideos.push(w);
        _setFilteredVideos(prevFiltered);
        _setVideosReady(prevReady);
        globalThis.window.t = prevT;
        globalThis.fetch = prevFetch;
    }

    return { comp, toasts, getRefilterCount: () => refilterCount, restore };
}

test('wallpickbatch_add_sends_only_unpicked', async () => {
    const unpicked = Array.from({ length: 1001 }, (_, i) => ({
        path: `file:///m/U-${String(i).padStart(4, '0')}.mp4`,
        user_rating: 0,
    }));
    const silver = { path: 'file:///m/SILVER.mp4', user_rating: 2 };
    const bronze = { path: 'file:///m/BRONZE.mp4', user_rating: 1 };
    const works = [silver, bronze, ...unpicked];
    const { comp, toasts, restore } = makeComp(works);
    const fq = createFetchQueue();
    globalThis.fetch = fq.fetchImpl;
    try {
        comp.msEnter();
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 1003);

        const jobPromise = comp.wallPickBatch();
        await fq.waitFor(1);

        const req1 = fq.requests[0];
        assert.equal(fq.requests.length, 1);
        assert.ok(req1.body.paths.length <= 500);
        assert.equal(req1.body.paths.length, 500);
        assert.equal(req1.body.tier, 'gold');
        assert.ok(!req1.body.paths.includes(silver.path));
        assert.ok(!req1.body.paths.includes(bronze.path));

        req1.respondOk();
        await fq.waitFor(2);

        // 第二批尚未放行前，第一批的卡已是金
        assert.equal(unpicked[0].user_rating, 3);
        assert.equal(unpicked[499].user_rating, 3);
        assert.equal(unpicked[500].user_rating, 0);
        assert.equal(silver.user_rating, 2);
        assert.equal(bronze.user_rating, 1);

        const req2 = fq.requests[1];
        assert.equal(req2.body.paths.length, 500);
        assert.equal(req2.body.tier, 'gold');
        assert.ok(!req2.body.paths.includes(silver.path));
        assert.ok(!req2.body.paths.includes(bronze.path));

        comp.wallJobStop();
        req2.respondOk();
        await flushMicrotasks();
        assert.equal(fq.requests.length, 2);
        await jobPromise;

        assert.equal(toasts.length, 1);
        assert.equal(toasts[0].type, 'warning');
        assert.equal(toasts[0].duration, 8000);
        assert.ok(toasts[0].msg.includes('showcase.wall.job_stopped'));
        assert.ok(toasts[0].msg.includes('showcase.wall.pick_added_count{"count":1000}'));
        assert.equal(toasts[0].action?.label, 'showcase.wall.undo');
    } finally {
        await fq.drain();
        restore();
    }
});

test('wallpickbatch_undo_only_successful', async () => {
    const gold = { path: 'file:///m/GOLD.mp4', user_rating: 3 };
    const silver = { path: 'file:///m/SILVER.mp4', user_rating: 2 };
    const bronze = { path: 'file:///m/BRONZE.mp4', user_rating: 1 };
    const fail = { path: 'file:///m/FAIL.mp4', user_rating: 3 };
    const works = [gold, silver, bronze, fail];
    const { comp, toasts, getRefilterCount, restore } = makeComp(works);
    const fq = createFetchQueue();
    globalThis.fetch = fq.fetchImpl;
    try {
        comp.msEnter();
        comp.msSelectAll();
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 4);

        const batchPromise = comp.wallPickBatch();
        await fq.waitFor(1);
        assert.equal(fq.requests[0].body.tier, 'none');
        fq.requests[0].respondOk([fail.path]);
        await flushMicrotasks();
        assert.equal(fq.requests.length, 1);
        await batchPromise;

        assert.equal(gold.user_rating, 0);
        assert.equal(silver.user_rating, 0);
        assert.equal(bronze.user_rating, 0);
        assert.equal(fail.user_rating, 3);

        assert.equal(toasts.length, 1);
        assert.equal(toasts[0].type, 'warning');
        assert.equal(toasts[0].duration, 8000);
        assert.ok(toasts[0].msg.includes('showcase.wall.pick_removed_count{"count":3}'));
        assert.ok(toasts[0].msg.includes('showcase.wall.pick_failed_count{"count":1}'));
        assert.equal(toasts[0].action?.label, 'showcase.wall.undo');

        const undoAction = toasts[0].action;
        comp.msExit();
        assert.equal(comp.msActive, false);
        comp.setWallStale(true);

        const beforeUndoReqs = fq.requests.length;
        const undoPromise = undoAction.onClick();
        assert.equal(comp.wallJob, null);

        const undoReqs = [];
        for (let i = 0; i < 3; i++) {
            await fq.waitFor(beforeUndoReqs + i + 1);
            const r = fq.requests[beforeUndoReqs + i];
            undoReqs.push(r);
            r.respondOk();
        }
        const undoPaths = undoReqs.flatMap((r) => r.body.paths);
        assert.equal(undoPaths.length, 3);
        assert.ok(!undoPaths.includes(fail.path));
        await flushMicrotasks();
        assert.equal(fq.requests.length, beforeUndoReqs + 3);
        await undoPromise;

        assert.equal(gold.user_rating, 3);
        assert.equal(silver.user_rating, 2);
        assert.equal(bronze.user_rating, 1);
        assert.equal(fail.user_rating, 3);
        assert.equal(comp.wallJob, null);
        assert.equal(toasts.at(-1).msg, 'showcase.wall.undone');
        assert.equal(toasts.at(-1).type, 'success');
        assert.equal(getRefilterCount(), 1);
    } finally {
        await fq.drain();
        restore();
    }
});

test('wallpickbatch_label_follows_stars', async () => {
    const gold = { path: 'file:///m/GOLD.mp4', user_rating: 3 };
    const silver = { path: 'file:///m/SILVER.mp4', user_rating: 2 };
    const bronze = { path: 'file:///m/BRONZE.mp4', user_rating: 1 };
    const unpicked = { path: 'file:///m/UNPICKED.mp4', user_rating: 0 };
    const works = [gold, silver, bronze, unpicked];
    const { comp, toasts, restore } = makeComp(works);
    const fq = createFetchQueue();
    globalThis.fetch = fq.fetchImpl;
    try {
        comp.msEnter(gold.path);
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 1);
        assert.equal(comp.msAllPicked, true);

        comp.msToggleClick(unpicked.path, false);
        assert.equal(comp.msCount, 2);
        assert.equal(comp.msAllPicked, false);

        comp.msToggleClick(unpicked.path, false);
        assert.equal(comp.msCount, 1);
        assert.equal(comp.msAllPicked, true);

        comp.msToggleClick(silver.path, false);
        comp.msToggleClick(bronze.path, false);
        assert.equal(comp.msCount, 3);
        assert.equal(comp.msAllPicked, true);

        comp.applyVrPick({ path: silver.path, value: 0, affected_paths: [silver.path] });
        assert.equal(comp.msAllPicked, false);

        // 恢復銀星，測試右鍵勾起沒星卡
        comp.applyVrPick({ path: silver.path, value: 2, affected_paths: [silver.path] });
        assert.equal(comp.msAllPicked, true);

        comp.wallMenuContextMenu({
            target: {
                closest: (sel) => (sel === '[data-wall-path]' ? { getAttribute: () => unpicked.path } : null),
            },
            preventDefault() {},
            button: 2,
            clientX: 0,
            clientY: 0,
        });
        assert.equal(comp.wallMenu?.items?.[0]?.labelKey, 'showcase.wall.pick');
        assert.equal(comp.msCount, 4);
        assert.equal(comp.msAllPicked, false);

        // 批次精選後，不重勾就變真
        const addPromise = comp.wallPickBatch();
        await fq.waitFor(1);
        assert.deepEqual(fq.requests[0].body.paths, [unpicked.path]);
        assert.equal(fq.requests[0].body.tier, 'gold');
        fq.requests[0].respondOk();
        await flushMicrotasks();
        assert.equal(fq.requests.length, 1);
        await addPromise;
        assert.equal(comp.msAllPicked, true);

        // 多選中按復原（走殼、有進度），完成後變假
        const undoAddAction = toasts.at(-1).action;
        const undoAddPromise = undoAddAction.onClick();
        await fq.waitFor(2);
        assert.notEqual(comp.wallJob, null);
        fq.requests[1].respondOk();
        await flushMicrotasks();
        assert.equal(fq.requests.length, 2);
        await undoAddPromise;
        assert.equal(unpicked.user_rating, 0);
        assert.equal(comp.msAllPicked, false);

        comp.msExit();
        assert.equal(comp.msAllPicked, false);

        // 復原中斷：金銀銅取消精選後按復原，第一個請求未放行時按停止 → 再失敗 → 只送剩下的
        comp.msEnter(gold.path);
        comp.msToggleClick(silver.path, false);
        comp.msToggleClick(bronze.path, false);
        assert.equal(comp.msActive, true);
        assert.equal(comp.msCount, 3);
        assert.equal(comp.msAllPicked, true);

        const rmIdx = fq.requests.length;
        const rmPromise = comp.wallPickBatch();
        await fq.waitFor(rmIdx + 1);
        assert.equal(fq.requests[rmIdx].body.tier, 'none');
        fq.requests[rmIdx].respondOk();
        await flushMicrotasks();
        assert.equal(fq.requests.length, rmIdx + 1);
        await rmPromise;
        assert.equal(comp.msAllPicked, false);

        const origByPath = new Map([
            [gold.path, { rating: 3, tier: 'gold' }],
            [silver.path, { rating: 2, tier: 'silver' }],
            [bronze.path, { rating: 1, tier: 'bronze' }],
        ]);

        // 第一次復原：第一個請求未放行時按停止
        const undo1Action = toasts.at(-1).action;
        const u1Start = fq.requests.length;
        const undo1Promise = undo1Action.onClick();
        await fq.waitFor(u1Start + 1);
        assert.notEqual(comp.wallJob, null);
        comp.wallJobStop();
        const firstPath = fq.requests[u1Start].body.paths[0];
        fq.requests[u1Start].respondOk();
        await flushMicrotasks();
        assert.equal(fq.requests.length, u1Start + 1);
        await undo1Promise;

        const remPaths = [gold.path, silver.path, bronze.path].filter((p) => p !== firstPath);
        const toast1 = toasts.at(-1);
        assert.equal(toast1.type, 'warning');
        assert.ok(toast1.msg.includes('showcase.wall.job_stopped'));
        assert.ok(toast1.msg.includes('showcase.wall.undone_count{"count":1}'));
        assert.equal(toast1.action?.label, 'showcase.wall.undo');

        // 第二次復原：整批失敗 → 仍帶「復原」
        const u2Start = fq.requests.length;
        const undo2Promise = toast1.action.onClick();
        for (let i = 0; i < 2; i++) {
            await fq.waitFor(u2Start + i + 1);
            fq.requests[u2Start + i].respondFail(500);
        }
        await flushMicrotasks();
        assert.equal(fq.requests.length, u2Start + 2);
        await undo2Promise;

        const toast2 = toasts.at(-1);
        assert.equal(toast2.type, 'error');
        assert.ok(toast2.msg.includes('showcase.wall.pick_failed_count{"count":2}'));
        assert.equal(toast2.action?.label, 'showcase.wall.undo');

        // 第三次復原：成功 → 只送剩下的兩部、各回原等級、不再帶「復原」
        const u3Start = fq.requests.length;
        const undo3Promise = toast2.action.onClick();
        const u3Reqs = [];
        for (let i = 0; i < 2; i++) {
            await fq.waitFor(u3Start + i + 1);
            const r = fq.requests[u3Start + i];
            u3Reqs.push(r);
            assert.equal(r.body.tier, origByPath.get(r.body.paths[0]).tier);
            r.respondOk();
        }
        await flushMicrotasks();
        assert.equal(fq.requests.length, u3Start + 2);
        const u3Paths = u3Reqs.flatMap((r) => r.body.paths);
        assert.deepEqual(new Set(u3Paths), new Set(remPaths));
        assert.ok(!u3Paths.includes(firstPath));
        await undo3Promise;

        assert.equal(gold.user_rating, 3);
        assert.equal(silver.user_rating, 2);
        assert.equal(bronze.user_rating, 1);
        const toast3 = toasts.at(-1);
        assert.equal(toast3.msg, 'showcase.wall.undone');
        assert.equal(toast3.action, undefined);
    } finally {
        await fq.drain();
        restore();
    }
});
