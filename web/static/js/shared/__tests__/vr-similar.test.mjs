// TASK-224b-T10：相似片牆狀態機（點選／內容／播完出牆與取消）
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createSimilar, STAR_COLORS } from '../vr/vr-similar.js';
import { PICK_GOLD_STAR } from '../vr/vr-tray.js';

function items(n = 12, extra = {}) {
    return Array.from({ length: n }, (_, i) => ({
        videoId: 100 + i,
        path: `/sim/${i}.mp4`,
        number: `N-${i}`,
        title: `T${i}`,
        coverUrl: `cover://${i}`,
        coverFullUrl: `full://${i}`,
        actresses: i === 0 ? ['唯', '葵'] : i === 1 ? [] : ['A'],
        userRating: i % 4,
        isVr: true,
        focal: { auto_focal: '', crop_mode: '' },
        ...extra,
    }));
}

function okBody(list) {
    return {
        ok: true,
        json: async () => ({
            results: list.map((it) => ({
                video_id: it.videoId,
                path: it.path,
                number: it.number,
                title: it.title,
                cover_url: it.coverUrl,
                cover_full_url: it.coverFullUrl,
                actresses: it.actresses,
                user_rating: it.userRating,
                is_vr: it.isVr,
            })),
        }),
    };
}

function harness(init = {}) {
    let now = 1000;
    let key = { videoId: 7, kind: 'vr' };
    let path = '/cur.mp4';
    let trayVis = true;
    let similarOpen = false;
    let stillsOpen = false;
    let autoOk = true;
    const opens = [];
    const closes = [];
    const switches = [];
    const fails = [];
    const clears = [];
    const pendingFetches = [];
    const fetch = (url, opts) => {
        const entry = { url, opts, resolve: null, reject: null };
        const p = new Promise((resolve, reject) => {
            entry.resolve = resolve;
            entry.reject = reject;
        });
        pendingFetches.push(entry);
        return p;
    };
    const api = createSimilar({
        fetch: init.fetch ?? fetch,
        now: () => now,
        getKey: () => key,
        getPath: () => path,
        openWall: (opts) => { opens.push(opts); similarOpen = true; },
        closeWall: () => { closes.push(1); similarOpen = false; },
        similarOpen: () => similarOpen,
        stillsOpen: () => stillsOpen,
        switchTo: (args) => { switches.push(args); return true; },
        noticeClear: (t) => { clears.push(t); },
        noticeFail: (k) => { fails.push(k); },
        trayVisible: () => trayVis,
        autoOk: () => autoOk,
        more: (n) => `+${n}`,
        ...init.deps,
    });
    return {
        api,
        opens,
        closes,
        switches,
        fails,
        clears,
        pendingFetches,
        set now(v) { now = v; },
        get now() { return now; },
        set key(v) { key = v; },
        get key() { return key; },
        set path(v) { path = v; },
        set trayVis(v) { trayVis = v; },
        set similarOpen(v) { similarOpen = v; },
        set stillsOpen(v) { stillsOpen = v; },
        set autoOk(v) { autoOk = v; },
        async resolveOk(list = items()) {
            const last = pendingFetches.at(-1);
            last.resolve(okBody(list));
            await Promise.resolve();
            await Promise.resolve();
        },
        async resolveEmpty() {
            const last = pendingFetches.at(-1);
            last.resolve({ ok: true, json: async () => ({ results: [] }) });
            await Promise.resolve();
            await Promise.resolve();
        },
        async resolveFail(kind = 'http') {
            const last = pendingFetches.at(-1);
            if (kind === 'throw') last.reject(new Error('net'));
            else if (kind === 'http') last.resolve({ ok: false, json: async () => ({}) });
            else last.resolve({ ok: true, json: async () => ({ not: 'json-shape' }) });
            await Promise.resolve();
            await Promise.resolve();
        },
    };
}

test('T10-S1 pick routes switchTo by card path; self and phases', async () => {
    const h = harness();
    const list = items();
    // seed shown via open
    h.api.toggle();
    assert.equal(h.pendingFetches.length, 1);
    await h.resolveOk(list);
    assert.equal(h.opens.length, 1);
    assert.equal(h.opens[0].items.length, 12);

    // pick 3rd card → that path
    h.switches.length = 0;
    h.api.pick(2);
    assert.deepEqual(h.switches, [{ path: '/sim/2.mp4' }]);

    // self by videoId
    h.switches.length = 0;
    h.key = { videoId: 102, kind: 'vr' };
    h.api.pick(2);
    assert.deepEqual(h.switches, []);

    // self by path
    h.key = { videoId: 7, kind: 'vr' };
    h.path = '/sim/5.mp4';
    h.api.pick(5);
    assert.deepEqual(h.switches, []);

    // during "checking" (wall stays open; pick still fires) — no stage gate on pick
    h.path = '/cur.mp4';
    h.api.pick(4);
    assert.deepEqual(h.switches, [{ path: '/sim/4.mp4' }]);

    // after fail wall still open → pick another still works
    h.switches.length = 0;
    h.api.pick(1);
    assert.deepEqual(h.switches, [{ path: '/sim/1.mp4' }]);
});

test('T10-S2 overrides, kind in URL/openWall/cache, non-empty only', async () => {
    assert.equal(STAR_COLORS.gold, PICK_GOLD_STAR);
    assert.equal(STAR_COLORS.bronze, '#e48b53');
    assert.equal(STAR_COLORS.silver, '#a8dcfc');

    const h = harness();
    h.key = { videoId: 7, kind: 'flat' };
    h.api.toggle();
    assert.match(h.pendingFetches[0].url, /\/api\/similar-covers\/7\?/);
    assert.match(h.pendingFetches[0].url, /kind=flat/);
    assert.match(h.pendingFetches[0].url, /limit=12/);
    await h.resolveOk(items());
    assert.equal(h.opens[0].kind, 'flat');
    assert.deepEqual(h.opens[0].starColors, STAR_COLORS);

    // cache hit same key — no new fetch
    h.api.toggle(); // close
    assert.equal(h.closes.length, 1);
    h.api.toggle(); // reopen from cache
    assert.equal(h.pendingFetches.length, 1);
    assert.equal(h.opens.length, 2);
    assert.equal(h.opens[1].kind, 'flat');

    // kind change → new cache key → new fetch
    h.api.toggle(); // close
    h.key = { videoId: 7, kind: 'vr' };
    h.api.toggle();
    assert.equal(h.pendingFetches.length, 2);
    assert.match(h.pendingFetches[1].url, /kind=vr/);
    await h.resolveOk(items());
    assert.equal(h.opens.at(-1).kind, 'vr');

    // overrides applied at open
    h.api.syncRating({ path: '/sim/0.mp4', value: 3 });
    h.api.toggle(); // close
    h.api.toggle(); // cache hit open
    const opened = h.opens.at(-1).items;
    assert.equal(opened[0].userRating, 3);
    assert.equal(opened[1].userRating, 1);

    // empty / fail not cached
    const h2 = harness();
    h2.api.toggle();
    await h2.resolveEmpty();
    assert.equal(h2.opens.length, 0);
    assert.deepEqual(h2.fails, ['similar_empty']);
    h2.fails.length = 0;
    h2.api.toggle();
    assert.equal(h2.pendingFetches.length, 2, 'empty not cached → refetch');
    await h2.resolveFail('http');
    assert.deepEqual(h2.fails, ['similar_failed']);
    h2.api.toggle();
    assert.equal(h2.pendingFetches.length, 3, 'fail not cached → refetch');
});

test('T10-S3 D2 table: button, auto discard, cancel vs reset, notices', async () => {
    // button: wall open → close + cancel inflight
    {
        const h = harness();
        h.api.toggle();
        assert.equal(h.api.pending(), true);
        // promote nothing; open wall first via resolve then toggle close
        await h.resolveOk();
        assert.equal(h.opens.length, 1);
        h.api.toggle();
        assert.equal(h.closes.length, 1);
        assert.equal(h.api.pending(), false);
    }

    // button while manual inflight → cancel, no open, no fail
    {
        const h = harness();
        h.api.toggle();
        assert.equal(h.api.pending(), true);
        h.api.toggle();
        assert.equal(h.api.pending(), false);
        await h.resolveOk();
        assert.equal(h.opens.length, 0);
        assert.deepEqual(h.fails, []);
    }

    // button while auto inflight → promote to manual (result opens + can fail)
    {
        const h = harness();
        h.api.auto();
        assert.equal(h.pendingFetches.length, 1);
        h.api.toggle(); // promote
        await h.resolveEmpty();
        assert.deepEqual(h.fails, ['similar_empty']);
    }

    // button: no videoId → ignore
    {
        const h = harness();
        h.key = { videoId: null, kind: 'vr' };
        h.api.toggle();
        assert.equal(h.pendingFetches.length, 0);
    }

    // button miss → clear notice + fetch
    {
        const h = harness();
        h.api.toggle();
        assert.deepEqual(h.clears, [1000]);
        assert.equal(h.pendingFetches.length, 1);
    }

    // result: tray hidden → no open (manual)
    {
        const h = harness();
        h.api.toggle();
        h.trayVis = false;
        await h.resolveOk();
        assert.equal(h.opens.length, 0);
    }

    // auto: stills open → no fetch
    {
        const h = harness();
        h.stillsOpen = true;
        assert.equal(h.api.auto(), false);
        assert.equal(h.pendingFetches.length, 0);
    }

    // auto: similar already open → keep, no refetch
    {
        const h = harness();
        h.api.toggle();
        await h.resolveOk();
        assert.equal(h.api.auto(), false);
        assert.equal(h.pendingFetches.length, 1);
    }

    // auto: result arrival reads autoOk now (not at trigger)
    {
        const h = harness();
        h.api.auto();
        h.autoOk = false; // user pressed play before result
        await h.resolveOk();
        assert.equal(h.opens.length, 0);
        assert.deepEqual(h.fails, []); // auto silent
    }

    // auto empty/fail silent
    {
        const h = harness();
        h.api.auto();
        await h.resolveEmpty();
        assert.equal(h.opens.length, 0);
        assert.deepEqual(h.fails, []);
        h.api.auto();
        await h.resolveFail('http');
        assert.deepEqual(h.fails, []);
    }

    // cancel: result caches but does not open
    {
        const h = harness();
        h.api.toggle();
        h.api.cancel();
        await h.resolveOk();
        assert.equal(h.opens.length, 0);
        // cache hit should open without fetch
        h.api.toggle();
        assert.equal(h.pendingFetches.length, 1);
        assert.equal(h.opens.length, 1);
    }

    // reset: discard result, no cache
    {
        const h = harness();
        h.api.toggle();
        h.api.reset();
        await h.resolveOk();
        assert.equal(h.opens.length, 0);
        h.api.toggle();
        assert.equal(h.pendingFetches.length, 2, 'reset drops cache');
    }

    // auto cache hit → open immediately when autoOk
    {
        const h = harness();
        h.api.toggle();
        await h.resolveOk();
        h.api.toggle(); // close wall
        assert.equal(h.api.auto(), true);
        assert.equal(h.opens.length, 2);
        assert.equal(h.pendingFetches.length, 1);
    }
});

test('BR1-F3 finish checks epoch/ticket after json(); pending until then', async () => {
    function delayedOk(list = items()) {
        let release;
        const body = new Promise((r) => { release = () => r({
            results: list.map((it) => ({
                video_id: it.videoId, path: it.path, number: it.number,
                title: it.title, cover_url: it.coverUrl, cover_full_url: it.coverFullUrl,
                actresses: it.actresses, user_rating: it.userRating, is_vr: it.isVr,
            })),
        }); });
        return { res: { ok: true, json: () => body }, release };
    }

    // cancel after headers, during json(): no open; result still caches
    {
        const delayed = delayedOk();
        const h = harness({ fetch: async () => delayed.res });
        h.api.toggle();
        await Promise.resolve();
        assert.equal(h.api.pending(), true, 'pending while json() in flight');
        h.api.cancel();
        h.similarOpen = false;
        // simulate user opening stills after cancel
        h.stillsOpen = true;
        delayed.release();
        await Promise.resolve();
        await Promise.resolve();
        assert.equal(h.opens.length, 0, 'cancel mid-json must not open');
        assert.equal(h.api.pending(), false);
        h.stillsOpen = false;
        h.api.toggle();
        assert.equal(h.opens.length, 1, 'cancel result may cache');
        assert.equal(h.pendingFetches.length, 0);
    }

    // reset after headers, during json(): no open; no cache → refetch
    {
        let fetches = 0;
        const delayed = delayedOk();
        const h = harness({
            fetch: async () => { fetches++; return delayed.res; },
        });
        h.api.toggle();
        await Promise.resolve();
        assert.equal(h.api.pending(), true);
        h.api.reset();
        delayed.release();
        await Promise.resolve();
        await Promise.resolve();
        assert.equal(h.opens.length, 0, 'reset mid-json must not open');
        h.api.toggle();
        assert.equal(fetches, 2, 'reset drops cache → new request');
    }
});
