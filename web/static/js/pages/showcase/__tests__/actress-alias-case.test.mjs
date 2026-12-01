// TASK-209b-T2: 大寫英文藝名別名修正 —— 女優牆與 Hero Card 各一支。
//
// harness 照 __tests__/pill-hero.test.mjs:1-95（自帶 resolve hook；合併
// stateVideos()＋stateActress()；stub window.t、$nextTick、saveState 等）。
// alias 種子不呼叫 _loadAliasMap()（模組單例，--test-isolation=none 下會被別檔
// 佔掉）；直接對 stateBaseMod._nameToGroup 寫小寫鍵，finally 內 delete 並
// _setActresses([])（FE-GUARD-48）。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;
if (typeof globalThis.window.scrollTo !== 'function') {
    globalThis.window.scrollTo = () => {};
}
globalThis.Alpine = globalThis.Alpine || {
    store: () => ({ toolbarOpen: false, showcaseHasSearch: false }),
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

const { stateVideos } = await import('../state-videos.js');
const { stateActress } = await import('../state-actress.js');
const stateBaseMod = await import('../state-base.js');
const { _setActresses } = stateBaseMod;

function makeComponent(overrides) {
    const c = Object.assign({}, stateVideos(), stateActress(), {
        pills: [],
        search: '',
        actressPills: [],
        actressSearch: '',
        mode: 'grid',
        showFavoriteActresses: false,
        lightboxOpen: false,
        _animGeneration: 0,
        _ghostFlyInFlight: false,
        page: 1,
        sort: 'date',
        order: 'desc',
        actressSort: 'recent',
        actressOrder: 'desc',
        applyFilterAndSort() {},
        applyActressFilterAndSort() {},
        saveState() {},
        showToast() {},
        closeLightbox() {},
        closeActressLightbox() {},
        $nextTick() {},
        $watch() {},
        _getActiveGrid() { return null; },
    }, overrides);
    return c;
}

test('[T2-wall-alias-case] 大寫／小寫／舊名搜得到她，出身地搜不到', () => {
    var group = ['RION', '舊名X'];
    stateBaseMod._nameToGroup['rion'] = group;
    stateBaseMod._nameToGroup['舊名x'] = group;
    try {
        _setActresses([
            { name: 'RION', is_favorite: true, hometown: '東京出身', agency: '某某事務所' },
            { name: 'SomeoneElse', is_favorite: false, hometown: '大阪', agency: '別家' },
        ]);
        var c = makeComponent({ actressPills: [] });
        for (const q of ['RION', 'rion', 'Rion', '舊名X', '舊名x']) {
            c.actressSearch = q;
            const names = c._computeFilteredActresses().map((a) => a.name);
            assert.ok(names.includes('RION'), `搜 ${q} 應命中 RION，實際 ${JSON.stringify(names)}`);
        }
        c.actressSearch = '東京出身';
        const miss = c._computeFilteredActresses().map((a) => a.name);
        assert.ok(!miss.includes('RION'), `搜出身地不應命中 RION，實際 ${JSON.stringify(miss)}`);
        c.actressSearch = '無關字';
        const none = c._computeFilteredActresses().map((a) => a.name);
        assert.ok(!none.includes('RION'), `搜無關字不應命中 RION，實際 ${JSON.stringify(none)}`);
        _setActresses([{ name: 'ALONE', is_favorite: false, hometown: '京都' }]);
        c.actressSearch = 'ALONE';
        const solo = c._computeFilteredActresses().map((a) => a.name);
        assert.ok(solo.includes('ALONE'), '查無別名群組的大寫藝名應以自身命中');
    } finally {
        delete stateBaseMod._nameToGroup['rion'];
        delete stateBaseMod._nameToGroup['舊名x'];
        _setActresses([]);
    }
});

test('[T2-hero-alias-case] 影片牆精準輸入大寫藝名或舊名 → Hero Card 命中', async () => {
    var group = ['RION', '舊名X'];
    stateBaseMod._nameToGroup['rion'] = group;
    stateBaseMod._nameToGroup['舊名x'] = group;
    try {
        _setActresses([
            { name: 'RION', is_favorite: true, hometown: '東京出身', agency: '某某事務所' },
            { name: 'SomeoneElse', is_favorite: false, hometown: '大阪', agency: '別家' },
        ]);
        for (const term of ['RION', 'rion', '舊名X']) {
            const c = makeComponent({ pills: [], search: term });
            await c._checkPreciseActressMatch(term, 'manual');
            assert.equal(c._isPreciseActressMatch, true, `輸入 ${term} 應命中`);
            assert.equal(c._matchedActress && c._matchedActress.name, 'RION', `輸入 ${term} 應命中 RION`);
        }
    } finally {
        delete stateBaseMod._nameToGroup['rion'];
        delete stateBaseMod._nameToGroup['舊名x'];
        _setActresses([]);
    }
});
