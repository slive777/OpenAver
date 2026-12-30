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
const { createPicker } = await import('../../../shared/vr/vr-pick.js');
const { createSimilar } = await import('../../../shared/vr/vr-similar.js');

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

test('頭盔點星成功後牆上同番號卡與相似片牆都是新等級', async () => {
    _allVideos.length = 0;
    try {
        const pathCur = 'file:///m/a/SAME-001.mp4';
        const pathOther = 'file:///m/b/SAME-001.mp4';
        const rawCur = { path: pathCur, user_rating: 0 };
        const workCur = normalizeWorkItem({ ...rawCur, versions: [rawCur] });
        const rawOther = { path: pathOther, user_rating: 0 };
        const workOther = normalizeWorkItem({ ...rawOther, versions: [rawOther] });
        _allVideos.push(workCur, workOther);

        const otherSets = [];
        const otherProxy = proxied(rawOther, otherSets);
        const showcase = Object.assign(statePickTier(), {
            paginatedVideos: [otherProxy],
            currentLightboxVideo: null,
            lightboxOpen: false,
            _pickHasInFlight: () => false,
            _pickFilterStale: () => false,
            applyFilterAndSort() {},
        });

        let similarOpen = false;
        const opens = [];
        const similar = createSimilar({
            fetch: async () => ({
                ok: true,
                json: async () => ({
                    results: [{
                        video_id: 202,
                        path: pathOther,
                        number: 'SAME-001',
                        title: 'Other',
                        cover_url: 'cover://202',
                        cover_full_url: 'full://202',
                        actresses: ['A'],
                        user_rating: 0,
                        is_vr: true,
                    }],
                }),
            }),
            now: () => 1000,
            getKey: () => ({ videoId: 101, kind: 'vr' }),
            getPath: () => pathCur,
            openWall: (opts) => { opens.push(opts); similarOpen = true; },
            closeWall: () => { similarOpen = false; },
            similarOpen: () => similarOpen,
            stillsOpen: () => false,
            switchTo: () => true,
            noticeClear: () => {},
            noticeFail: () => {},
            trayVisible: () => true,
            autoOk: () => true,
            more: (n) => `+${n}`,
        });

        // 先開一次相似牆把舊等級（0）寫進快取，再關起來
        similar.toggle();
        await Promise.resolve();
        await Promise.resolve();
        assert.equal(opens.length, 1);
        assert.equal(opens[0].items[0].userRating, 0);
        similar.toggle();

        let vrWork = { video_id: 101, user_rating: 0, justGold: false };
        const picker = createPicker({
            fetch: async () => ({
                ok: true,
                json: async () => ({
                    success: true,
                    results: [{ ok: true }],
                    affected_paths: [pathCur, pathOther],
                }),
            }),
            getWork: () => vrWork,
            getPath: () => pathCur,
            patchWork: (patch) => { vrWork = { ...vrWork, ...patch }; },
            onPick: (payload) => {
                showcase.applyVrPick(payload);
                similar.syncRating(payload);
            },
            onFail: () => {},
        });

        await picker.click();

        assert.equal(rawOther.user_rating, 3, '牆上另一部應跟著變成金');
        assert.ok(otherSets.some(([k, v]) => k === 'user_rating' && v === 3), '牆上另一部應經 Proxy 寫入');

        similar.toggle();
        await Promise.resolve();
        await Promise.resolve();
        assert.equal(opens.at(-1).items[0].userRating, 3, '重開相似片牆後該項目應為金');
    } finally {
        _allVideos.length = 0;
    }
});
