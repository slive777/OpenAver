// TASK-224b-T7：PICK-U3 applyVrPick 對 Proxy 卡／燈箱同步
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key, p) => (p ? key + '|' + p.tier + '>' + p.next : key);
globalThis.document = {
    querySelector() { return null; },
    querySelectorAll() { return { length: 0 }; },
    addEventListener() {},
    body: { classList: { remove() {}, add() {}, contains() { return false; } } },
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

const { statePickTier } = await import('../state-pick-tier.js');
const { _allVideos } = await import('@/showcase/state-base.js');
const { normalizeWorkItem } = await import('@/showcase/work-versions.js');

function proxied(raw, sets) {
    return new Proxy(raw, {
        set(target, key, value) {
            sets.push([key, value]);
            target[key] = value;
            return true;
        },
    });
}

test('PICK-U3 applyVrPick writes Proxy card and lightbox', () => {
    _allVideos.length = 0;
    const sets = [];
    const rawA = { path: 'file:///m/A.mp4', user_rating: 0, number: 'A-001' };
    const rawB = { path: 'file:///m/A-cd2.mp4', user_rating: 0, number: 'A-001' };
    const work = normalizeWorkItem({ ...rawA, versions: [rawA, rawB] });
    _allVideos.push(work);

    // Proxy 包 rawA；paginatedVideos 與 currentLightboxVideo 指向同一個 Proxy
    const cardProxy = proxied(rawA, sets);

    const filterCalls = [];
    const c = Object.assign(statePickTier(), {
        paginatedVideos: [cardProxy],
        currentLightboxVideo: cardProxy,
        lightboxOpen: true,
        _pickHasInFlight: () => false,
        _pickFilterStale: () => true,
        applyFilterAndSort() { filterCalls.push(1); },
    });
    assert.equal(c.paginatedVideos[0], cardProxy);
    assert.equal(c.currentLightboxVideo, cardProxy);

    c.applyVrPick({ path: 'file:///m/A.mp4', value: 3 });

    assert.equal(rawA.user_rating, 3);
    assert.equal(rawB.user_rating, 3);
    assert.ok(sets.some(([k, v]) => k === 'user_rating' && v === 3));
    // 燈箱開著不重篩
    assert.equal(filterCalls.length, 0);

    // 燈箱關且 stale 才呼叫
    c.lightboxOpen = false;
    c.applyVrPick({ path: 'file:///m/A.mp4', value: 0 });
    assert.equal(rawA.user_rating, 0);
    assert.equal(filterCalls.length, 1);

    // 都找不到＝空操作
    const before = filterCalls.length;
    c.applyVrPick({ path: 'file:///m/missing.mp4', value: 3 });
    assert.equal(filterCalls.length, before);
    assert.equal(rawA.user_rating, 0);
});
