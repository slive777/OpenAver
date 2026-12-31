// 233b-T5: 多選期間封鎖與離開套用
// 併入真的 stateBase / stateVideos / stateHiddenSources / stateLightbox / statePickTier / stateWallSelect
// （不把 applyFilterAndSort 換成假的）。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.localStorage = { getItem() { return null; }, setItem() {}, removeItem() {} };
globalThis.window = globalThis;
globalThis.window.t = (key) => key;
globalThis.window.location = { pathname: '/showcase', search: '' };
globalThis.window.history = { replaceState(_s, _t, u) {
    const parsed = new URL(u, 'http://localhost');
    globalThis.window.location.search = parsed.search;
} };
globalThis.document = {
    querySelector() { return null; },
    body: { classList: { remove() {}, add() {}, contains() { return false; } } },
};

const IMPORTMAP = {
    '@/settings/': 'pages/settings/', '@/shared/': 'shared/', '@/components/': 'components/',
    '@/search/': 'pages/search/', '@/showcase/': 'pages/showcase/', '@/scanner/': 'pages/scanner/',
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
    if (specifier.startsWith('@/')) return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const base = await import('../state-base.js');
const { _allVideos, _videos, _filteredVideos, _setAllVideos, _setVideos, _setFilteredVideos, _setVideosReady } = base;
const { stateVideos } = await import('../state-videos.js');
const { stateHiddenSources } = await import('../state-hidden-sources.js');
const { stateLightbox } = await import('../state-lightbox.js');
const { statePickTier } = await import('../state-pick-tier.js');
const { stateWallSelect } = await import('../state-wall-select.js');

const SOURCES = ['D:\\電影', 'E:\\FC2'];
const OFFLINE_D = [{ reason: 'unreachable', display: 'D:', members: ['D:\\電影'] }];

const makeVideo = (i, extra = {}) => ({
    number: `ABC-${String(i).padStart(3, '0')}`,
    title: `Title ${String(i).padStart(3, '0')}`,
    path: `file:///m/ABC-${String(i).padStart(3, '0')}.mp4`,
    src: i % 2 === 0 ? 0 : 1,
    user_rating: 0,
    ...extra,
});

const pathsOf = (arr) => arr.map((v) => v.path);

function makeGate() {
    let release;
    const promise = new Promise((resolve) => { release = resolve; });
    return { promise, release };
}

async function flushMicrotasks(n = 30) {
    for (let i = 0; i < n; i++) await Promise.resolve();
}

function resetModuleState() {
    _setAllVideos([]);
    _setVideos([]);
    _setFilteredVideos([]);
    _setVideosReady(false);
}

function setupComponent(items, overrides = {}) {
    _setAllVideos(items);
    _setVideos(items);
    _setFilteredVideos(items);
    _setVideosReady(true);
    globalThis.window.location = { pathname: '/showcase', search: '' };
    const c = Object.assign(
        {},
        base.stateBase.call({ $persist: (o) => ({ as: () => o }) }),
        stateVideos(),
        stateHiddenSources(),
        stateLightbox(),
        statePickTier(),
        stateWallSelect(),
        {
            mode: 'list',
            perPage: 10,
            page: 1,
            pills: [],
            search: '',
            sort: 'title',
            order: 'asc',
            _heroCardReconcilePending: false,
            showFavoriteActresses: false,
            $nextTick(fn) { if (typeof fn === 'function') fn(); },
            _reconcileHeroCard() {},
        },
        overrides,
    );
    c.videoCount = _videos.length;
    c.hiddenCount = _allVideos.length - _videos.length;
    c.applyFilterAndSort();
    return c;
}

test('wallblock_refilter_sources_keep_wall', async (t) => {
    await t.test('applyVrPick', () => {
        const items = [
            makeVideo(1, { user_rating: 1 }),
            makeVideo(2, { user_rating: 1 }),
            makeVideo(3, { user_rating: 1 }),
        ];
        try {
            const c = setupComponent(items, { pills: [{ dim: 'pick', value: '1' }] });
            const target = items[1].path;
            assert.equal(c.msEnter(target), true);
            assert.equal(c.msActive, true);
            const snapPaths = pathsOf(_filteredVideos);
            const snapMarks = { ...c.msMarks };

            c.applyVrPick({ path: target, value: 0 });

            assert.deepEqual(pathsOf(_filteredVideos), snapPaths);
            assert.deepEqual(c.msMarks, snapMarks);
        } finally {
            resetModuleState();
        }
    });

    await t.test('status 回來', async () => {
        const items = [
            makeVideo(0, { src: 0 }),
            makeVideo(1, { src: 1 }),
            makeVideo(2, { src: 0 }),
            makeVideo(3, { src: 1 }),
        ];
        const prevFetch = globalThis.fetch;
        try {
            const c = setupComponent(items, {
                hideUnreachable: true,
                _hsSources: SOURCES,
                _hsOfflineKeys: [],
            });
            const target = items[0].path;
            assert.equal(c.msEnter(target), true);
            assert.equal(c.msActive, true);
            const snapPaths = pathsOf(_filteredVideos);
            const snapMarks = { ...c.msMarks };
            const snapVideoCount = c.videoCount;
            const snapHiddenCount = c.hiddenCount;

            globalThis.fetch = async () => ({
                ok: true,
                status: 200,
                json: async () => OFFLINE_D,
            });
            await c._hsFetchStatus();

            assert.deepEqual(pathsOf(_filteredVideos), snapPaths);
            assert.deepEqual(c.msMarks, snapMarks);
            assert.equal(c.videoCount, snapVideoCount);
            assert.equal(c.hiddenCount, snapHiddenCount);

            // 離開後才套用：掉線那顆碟的片收起，片數跟著變
            c.msExit();
            await flushMicrotasks();

            assert.deepEqual(pathsOf(_filteredVideos), [items[1].path, items[3].path]);
            assert.equal(c.videoCount, 2);
            assert.equal(c.hiddenCount, 2);
        } finally {
            globalThis.fetch = prevFetch;
            resetModuleState();
        }
    });
});

test('wallblock_inflight_reload_waits_for_exit', async (t) => {
    const initialItems = () => [
        makeVideo(1, { title: 'keep alpha' }),
        makeVideo(2, { title: 'keep beta' }),
        makeVideo(3, { title: 'other gamma' }),
    ];
    const updatedItems = () => [
        makeVideo(1, { title: 'keep alpha v2' }),
        makeVideo(2, { title: 'keep beta' }),
        makeVideo(3, { title: 'other gamma' }),
    ];

    await t.test('成功', async () => {
        const gate = makeGate();
        const prevFetch = globalThis.fetch;
        let fetchCount = 0;
        globalThis.fetch = async () => {
            fetchCount++;
            if (fetchCount === 1) await gate.promise;
            return {
                ok: true,
                status: 200,
                json: async () => ({ success: true, videos: updatedItems(), sources: SOURCES }),
            };
        };
        try {
            const c = setupComponent(initialItems(), { search: 'keep' });
            const snapPaths = pathsOf(_filteredVideos);
            assert.equal(snapPaths.length, 2, '篩選條件必須真的濾掉至少一片');
            const snapVideoCount = c.videoCount;
            const snapHiddenCount = c.hiddenCount;

            const reloading = c._reloadWallKeepLightbox(null, {});
            assert.equal(c.msEnter(snapPaths[0]), true);
            assert.equal(c.msActive, true);
            const snapMarks = { ...c.msMarks };

            gate.release();
            await reloading;
            await flushMicrotasks();

            assert.deepEqual(pathsOf(_filteredVideos), snapPaths);
            assert.deepEqual(c.msMarks, snapMarks);
            assert.equal(c.videoCount, snapVideoCount);
            assert.equal(c.hiddenCount, snapHiddenCount);
            assert.equal(c.error, '');
            assert.equal(_filteredVideos[0].title, 'keep alpha', '多選中仍為舊物件');
            assert.equal(fetchCount, 1);

            c.msExit();
            await flushMicrotasks();

            assert.equal(fetchCount, 2, '離開後恰好重放一次');
            assert.deepEqual(pathsOf(_filteredVideos), snapPaths, '離開後仍套用篩選條件');
            assert.equal(_filteredVideos[0].title, 'keep alpha v2', '離開後牆上是新資料');
        } finally {
            gate.release();
            globalThis.fetch = prevFetch;
            resetModuleState();
        }
    });

    await t.test('500', async () => {
        const gate = makeGate();
        const prevFetch = globalThis.fetch;
        let fetchCount = 0;
        globalThis.fetch = async () => {
            fetchCount++;
            if (fetchCount === 1) await gate.promise;
            return { ok: false, status: 500 };
        };
        try {
            const c = setupComponent(initialItems(), { search: 'keep' });
            const snapPaths = pathsOf(_filteredVideos);
            assert.equal(snapPaths.length, 2);
            const snapVideoCount = c.videoCount;
            const snapHiddenCount = c.hiddenCount;

            const reloading = c._reloadWallKeepLightbox(null, {});
            assert.equal(c.msEnter(snapPaths[0]), true);
            assert.equal(c.msActive, true);
            const snapMarks = { ...c.msMarks };

            gate.release();
            await reloading;
            await flushMicrotasks();

            assert.deepEqual(pathsOf(_filteredVideos), snapPaths);
            assert.deepEqual(c.msMarks, snapMarks);
            assert.equal(c.videoCount, snapVideoCount);
            assert.equal(c.hiddenCount, snapHiddenCount);
            assert.equal(c.error, '');
        } finally {
            gate.release();
            globalThis.fetch = prevFetch;
            resetModuleState();
        }
    });

    await t.test('reject', async () => {
        const gate = makeGate();
        const prevFetch = globalThis.fetch;
        let fetchCount = 0;
        globalThis.fetch = async () => {
            fetchCount++;
            if (fetchCount === 1) await gate.promise;
            throw new Error('network error');
        };
        try {
            const c = setupComponent(initialItems(), { search: 'keep' });
            const snapPaths = pathsOf(_filteredVideos);
            assert.equal(snapPaths.length, 2);
            const snapVideoCount = c.videoCount;
            const snapHiddenCount = c.hiddenCount;

            const reloading = c._reloadWallKeepLightbox(null, {});
            assert.equal(c.msEnter(snapPaths[0]), true);
            assert.equal(c.msActive, true);
            const snapMarks = { ...c.msMarks };

            gate.release();
            await reloading;
            await flushMicrotasks();

            assert.deepEqual(pathsOf(_filteredVideos), snapPaths);
            assert.deepEqual(c.msMarks, snapMarks);
            assert.equal(c.videoCount, snapVideoCount);
            assert.equal(c.hiddenCount, snapHiddenCount);
            assert.equal(c.error, '');
        } finally {
            gate.release();
            globalThis.fetch = prevFetch;
            resetModuleState();
        }
    });
});

test('wallblock_exit_applies_changes_keeps_page', async () => {
    const items = Array.from({ length: 35 }, (_, i) => makeVideo(i, { user_rating: 1 }));
    try {
        const c = setupComponent(items, {
            sort: 'title',
            order: 'asc',
            perPage: 10,
            pills: [{ dim: 'pick', value: '1' }],
        });
        c.page = 2;
        c.updatePagination();
        assert.equal(c.totalPages, 4);
        const page2First = c.paginatedVideos[0].path;
        assert.equal(c.msEnter(page2First), true);
        assert.equal(c.msActive, true);

        c.applyVrPick({ path: page2First, value: 0 });
        assert.ok(pathsOf(_filteredVideos).includes(page2First), '多選中取消精選的片先不移走');

        c.msExit();
        await flushMicrotasks();

        assert.equal(pathsOf(_filteredVideos).includes(page2First), false, '離開後取消精選的片應已移除');
        assert.equal(c.page, 2, '離開後頁碼維持第 2 頁');
    } finally {
        resetModuleState();
    }
});

test('wallblock_unapplied_search_blocks_entry', () => {
    const items = [makeVideo(1, { title: 'abc' }), makeVideo(2, { title: 'abcdef' })];
    try {
        const c = setupComponent(items, { search: 'abc' });
        c.search = 'abcd';
        assert.equal(c.msEnter(items[0].path), false);
        assert.equal(c.msActive, false);
    } finally {
        resetModuleState();
    }
});
