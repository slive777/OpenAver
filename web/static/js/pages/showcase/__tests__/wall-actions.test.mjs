// TASK-233b-T3: 單片精選／取消＋復原、下載劇照分類提示

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;
globalThis.document = {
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

const { _allVideos } = await import('@/showcase/state-base.js');
const { statePickTier } = await import('../state-pick-tier.js');
const { stateWallActions } = await import('../state-wall-actions.js');
const { stateLightbox } = await import('../state-lightbox.js');

function makeComp(video) {
    _allVideos.length = 0;
    if (video) _allVideos.push(video);
    const toasts = [];
    const comp = {
        ...statePickTier(),
        ...stateWallActions(),
        ...stateLightbox(),
        lightboxOpen: false,
        paginatedVideos: video ? [video] : [],
        currentLightboxVideo: null,
        _pickInFlight: {},
        _fetchSamplesFailed: {},
        _fetchSamplesLoading: false,
        _pickHasInFlight() {
            return Object.values(this._pickInFlight).some(Boolean);
        },
        _pickFilterStale() { return false; },
        applyFilterAndSort() {},
        refreshVideoData: async () => {},
        showToast(msg, type, duration, action) {
            toasts.push({ msg, type, duration, action });
        },
    };
    return { comp, toasts };
}

test('wallpick_undo_restores_previous_tier', async () => {
    const video = { path: 'file:///m/SILVER-001.mp4', user_rating: 2 };
    const { comp, toasts } = makeComp(video);
    const bodies = [];
    const prevFetch = globalThis.fetch;
    globalThis.fetch = async (url, opts) => {
        const body = JSON.parse(opts.body);
        bodies.push(body);
        return {
            ok: true,
            status: 200,
            json: async () => ({
                success: true,
                results: [{ ok: true }],
                affected_paths: body.paths,
            }),
        };
    };
    try {
        await comp.wallPickSingle(video);
        assert.equal(bodies.length, 1);
        assert.equal(bodies[0].tier, 'none');
        assert.equal(video.user_rating, 0);
        assert.equal(toasts.length, 1);
        assert.equal(toasts[0].msg, 'showcase.wall.pick_removed');
        assert.equal(toasts[0].action?.label, 'showcase.wall.undo');

        await toasts[0].action.onClick();
        assert.equal(bodies.length, 2);
        assert.equal(bodies[1].tier, 'silver');
        assert.equal(video.user_rating, 2);
        assert.equal(toasts.at(-1).msg, 'showcase.wall.undone');
    } finally {
        globalThis.fetch = prevFetch;
    }
});

test('wallpick_failure_is_not_success', async () => {
    const cases = [
        {
            name: 'results[0].ok=false',
            resp: () => ({
                ok: true,
                status: 200,
                json: async () => ({ success: true, results: [{ ok: false }], affected_paths: [] }),
            }),
        },
        {
            name: 'HTTP 500',
            resp: () => ({
                ok: false,
                status: 500,
                json: async () => ({ success: false }),
            }),
        },
    ];
    for (const c of cases) {
        const video = { path: 'file:///m/FAIL-001.mp4', user_rating: 0 };
        const { comp, toasts } = makeComp(video);
        let calls = 0;
        const prevFetch = globalThis.fetch;
        globalThis.fetch = async () => {
            calls += 1;
            return c.resp();
        };
        try {
            await comp.wallPickSingle(video);
            assert.equal(calls, 1, c.name);
            assert.equal(video.user_rating, 0, c.name);
            assert.equal(toasts.length, 1, c.name);
            assert.equal(toasts[0].msg, 'showcase.pick.save_failed', c.name);
            assert.equal(toasts[0].type, 'error', c.name);
        } finally {
            globalThis.fetch = prevFetch;
        }
    }
});

test('wallsamples_unreachable_vs_not_found', async () => {
    const videoA = { path: 'file:///m/UNREACH-001.mp4', number: 'UNREACH-001', sample_images: [] };
    const videoB = { path: 'file:///m/NOTFOUND-002.mp4', number: 'NOTFOUND-002', sample_images: [] };
    const { comp, toasts } = makeComp(videoA);
    _allVideos.push(videoB);
    const prevFetch = globalThis.fetch;
    try {
        globalThis.fetch = async () => ({
            ok: true,
            status: 200,
            json: async () => ({ success: true, extrafanart_written: 0, lookup: 'unreachable' }),
        });
        await comp.fetchSamples(videoA);
        assert.equal(toasts[0].msg, 'showcase.wall.samples_unreachable');
        assert.equal(toasts[0].type, 'warning');
        assert.equal(Boolean(comp._fetchSamplesFailed[videoA.path]), false);

        globalThis.fetch = async () => ({
            ok: true,
            status: 200,
            json: async () => ({ success: true, extrafanart_written: 0, lookup: 'empty' }),
        });
        await comp.fetchSamples(videoB);
        assert.equal(toasts[1].msg, 'showcase.wall.samples_not_found');
        assert.equal(toasts[1].type, 'info');
        assert.equal(comp._fetchSamplesFailed[videoB.path], true);
    } finally {
        globalThis.fetch = prevFetch;
    }
});
