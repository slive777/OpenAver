import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
window.t = (key) => key;
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const { stateLightbox } = await import('../state-lightbox.js');
const { mergeState } = await import('@/shared/merge-state.js');

function component(events) {
    const c = mergeState(stateLightbox());
    c.showToast = (message, kind) => events.push(['toast', message, kind]);
    c.refreshVideoData = async (video) => events.push(['refresh', video]);
    c.frameSearchRun = async (video, options) => events.push(['frame', video, options]);
    return c;
}

test('enrichVideo routes only lookup empty to frame search', async () => {
    const video = { path: '/a', number: 'ABC-123', has_cover: false };
    for (const result of [
        { lookup: 'empty', success: false }, { lookup: 'empty' }, { lookup: 'empty', success: true },
        { lookup: 'unreachable', success: false }, { lookup: 'unreachable', success: true, nfo_written: true },
        { lookup: 'unknown', success: false, error: 'old error' }, { success: false },
        { success: false, cover_written: true, error: 'nfo' }, { lookup: null, success: true, nfo_written: true },
    ]) {
        const events = [];
        const c = component(events);
        globalThis.fetch = async (url, options) => {
            events.push(['fetch', url, JSON.parse(options.body)]);
            return { json: async () => result };
        };
        await c.enrichVideo(video);
        assert.equal(events.filter((e) => e[0] === 'fetch').length, 1);
        assert.equal(events[0][1], '/api/enrich-single?manual=1');
        assert.equal(events[0][2].overwrite_existing, false);
        const frames = events.filter((e) => e[0] === 'frame');
        assert.equal(frames.length, result.lookup === 'empty' ? 1 : 0);
        if (result.lookup === 'empty') {
            assert.deepEqual(events.slice(1), [
                ...(result.success ? [['refresh', video]] : []),
                ['toast', 'showcase.frame_search.searching', 'info'],
                ['frame', video, { origin: 'magnifier' }],
            ]);
        } else if (result.lookup === 'unreachable') {
            assert.deepEqual(events.slice(1), result.success
                ? [['refresh', video], ['toast', 'showcase.frame_search.sources_unreachable_partial', 'warning']]
                : [['toast', 'showcase.frame_search.sources_unreachable', 'error']]);
        } else if (result.success) {
            assert.deepEqual(events.slice(1), [['refresh', video], ['toast', 'showcase.enrich.success', 'success']]);
        } else {
            assert.deepEqual(events.slice(1), [
                ['toast', result.error || 'showcase.enrich.failed', 'error'],
                ...(result.cover_written ? [['refresh', video]] : []),   // 資料檔沒存成、封面已補上
            ]);
        }
    }
    const events = [];
    const c = component(events);
    globalThis.fetch = async () => { throw new Error('offline'); };
    await c.enrichVideo(video);
    assert.deepEqual(events, [['toast', 'showcase.enrich.failed', 'error']]);
});

test('enrichVideo without number goes straight to frame search and holds single flight', async () => {
    for (const reject of [false, true]) {
        const events = [];
        const c = component(events);
        const video = { path: '/a', number: null };
        let settle;
        c.frameSearchRun = (v, options) => {
            events.push(['frame', v, options]);
            return new Promise((resolve, fail) => { settle = reject ? () => fail(new Error('failed')) : resolve; });
        };
        globalThis.fetch = async () => { events.push(['fetch']); return { json: async () => ({}) }; };
        const first = c.enrichVideo(video);
        const second = c.enrichVideo({ path: '/b', number: 'OTHER' });
        try {
            assert.equal(c._enriching, true);
            assert.deepEqual(events, [['frame', video, { origin: 'magnifier' }]]);
        } finally {
            if (settle) settle();
            await Promise.all([first, second]);
        }
        assert.equal(c._enriching, false);
    }
});


test('enrichVideo requests fill_missing only when the NFO exists but the cover is missing', async () => {
    for (const [has_cover, has_nfo, borrowed_from, mode] of [
        [false, false, null, 'refresh_full'], [true, false, null, 'fill_missing'],
        [false, true, 'other', 'refresh_full'], [false, true, null, 'fill_missing'],
    ]) {
        const events = [];
        const c = component(events);
        const video = { path: '/a', number: 'ABC-123', has_cover, has_nfo, borrowed_from };
        globalThis.fetch = async (url, options) => {
            events.push(['fetch', url, JSON.parse(options.body)]);
            return { json: async () => ({ success: false }) };
        };
        await c.enrichVideo(video);
        assert.deepEqual(events[0], ['fetch', '/api/enrich-single?manual=1', {
            file_path: '/a', number: 'ABC-123', mode, write_nfo: true, write_cover: true,
            overwrite_existing: false, readonly_action: 'ingest',
        }]);
    }
});

test('enrichVideo reports whether anything was added', async () => {
    for (const [result, expected] of [
        [{ lookup: 'unknown', success: true }, ['showcase.enrich.nothing_added', 'info', false]],
        [{ lookup: null, success: true }, ['showcase.enrich.nothing_added', 'info', false]],
        [{ lookup: 'unreachable', success: true }, ['showcase.frame_search.sources_unreachable', 'error', false]],
        [{ lookup: 'unreachable', success: true, cover_written: true }, ['showcase.frame_search.sources_unreachable_partial', 'warning', true]],
        [{ lookup: 'unknown', success: true, fields_filled: ['title'] }, ['showcase.enrich.success', 'success', true]],
        [{ lookup: 'unknown', success: true, nfo_written: true }, ['showcase.enrich.success', 'success', true]],
        [{ lookup: 'unknown', success: true, extrafanart_written: 1 }, ['showcase.enrich.success', 'success', true]],
        [{ lookup: 'empty', success: false }, ['showcase.frame_search.searching', 'info', false]],
    ]) {
        const events = [];
        const c = component(events);
        const video = { path: '/a', number: 'ABC-123' };
        globalThis.fetch = async () => ({ json: async () => result });
        await c.enrichVideo(video);
        assert.deepEqual(events.find((e) => e[0] === 'toast'), ['toast', expected[0], expected[1]]);
        assert.equal(events.some((e) => e[0] === 'refresh'), expected[2]);
        assert.equal(events.some((e) => e[0] === 'frame'), result.lookup === 'empty');
    }
});

test('refreshVideoData reload reanchors lightbox on merge and respects user switch during fetchVideos', async () => {
    const prevFetch = globalThis.fetch;
    const prevAlpine = globalThis.Alpine;
    const prevDocument = globalThis.document;
    globalThis.Alpine = prevAlpine || { store: () => ({}) };
    globalThis.document = prevDocument || {
        querySelector() { return null; },
        body: { classList: { add() {}, remove() {}, contains() { return false; } } },
    };
    const { stateVideos } = await import('../state-videos.js');
    const { normalizeWorkItem } = await import('../work-versions.js');
    const B = await import('../state-base.js');

    const p1 = { path: 'file:///m/SIVR-518_1_8K.mp4', number: 'SIVR-518' };
    const p2 = { path: 'file:///m/SIVR-518_2_8K.mp4', number: 'SIVR-518' };
    const other = { path: 'file:///m/OTHER-001.mp4', number: 'OTHER-001' };

    const makeComp = (cur, onFetchVideos) => mergeState(stateLightbox(), stateVideos(), {
        lightboxOpen: true,
        currentLightboxVideo: cur,
        page: 1,
        paginatedVideos: [],
        _recomputeVisible() {
            B._setFilteredVideos(B._allVideos);
            B._videos.splice(0, B._videos.length, ...B._allVideos);
        },
        applyFilterAndSort() {},
        updatePagination() {},
        _syncPageState() {},
        _refreshLbFullBlurUp() {},
        _refreshLbActorAges() {},
        closeLightbox() { this._closed++; this.lightboxOpen = false; },
        _closed: 0,
        showToast() {},
        _lbPlotRefreshAfterDataChange() {},
        ...(onFetchVideos ? { fetchVideos: onFetchVideos } : {}),
    });

    try {
        // Case A: 燈箱開在 p2，補資料後合併成 p1 → 燈箱維持開啟並重錨到 p1
        const old = normalizeWorkItem({ ...p2, versions: [{ ...p2 }, { ...p1 }] });
        const merged = { ...p1, part_tokens: ['part1', 'part2'], member_sig: 'abcdef0123', member_paths: [p1.path, p2.path], versions: [] };
        B._allVideos.length = 0;
        B._videos.length = 0;
        B._allVideos.push(old);
        globalThis.fetch = async (u) => ({
            ok: true,
            status: 200,
            json: async () => u.includes('enrich-single')
                ? { success: true, nfo_written: true }
                : u.includes('/videos')
                    ? { success: true, videos: [{ ...merged }] }
                    : { success: true, video: { ...merged } },
        });
        const c1 = makeComp(old);
        await c1.enrichVideo(old);
        assert.equal(c1._closed, 0, '合併後不得關閉燈箱');
        assert.equal(c1.lightboxOpen, true);
        assert.equal(c1.currentLightboxVideo.path, p1.path);

        // Case B: fetchVideos 等待期間使用者已切到 other → 不得拉回 merged
        const old2 = normalizeWorkItem({ ...p2, versions: [{ ...p2 }, { ...p1 }] });
        B._allVideos.length = 0;
        B._videos.length = 0;
        B._allVideos.push(old2, other);
        let c2;
        c2 = makeComp(old2, async () => {
            c2.currentLightboxVideo = other;
            B._allVideos.splice(0, B._allVideos.length, { ...merged }, other);
        });
        globalThis.fetch = async (u) => ({
            ok: true,
            status: 200,
            json: async () => u.includes('enrich-single')
                ? { success: true, nfo_written: true }
                : { success: true, video: { ...merged } },
        });
        await c2.enrichVideo(old2);
        assert.equal(c2._closed, 0);
        assert.equal(c2.currentLightboxVideo.path, other.path, '使用者已切到別部，不得被拉回');
    } finally {
        globalThis.fetch = prevFetch;
        globalThis.Alpine = prevAlpine;
        globalThis.document = prevDocument;
        B._allVideos.length = 0;
        B._videos.length = 0;
        B._setFilteredVideos([]);
    }
});
