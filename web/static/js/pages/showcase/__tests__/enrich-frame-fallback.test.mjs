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
        { lookup: 'unreachable', success: false }, { lookup: 'unreachable', success: true },
        { lookup: 'unknown', success: false, error: 'old error' }, { success: false },
        { lookup: null, success: true },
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
            assert.deepEqual(events.slice(1), [['toast', result.error || 'showcase.enrich.failed', 'error']]);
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
