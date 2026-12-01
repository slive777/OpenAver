import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,n){return n(s.startsWith('@/') ? ${JSON.stringify(root)}+s.slice(2).replace(/^showcase\\//,'pages/showcase/') : s,c)}`)}`, import.meta.url);

import * as pills from '../../../shared/actress-pill-filter.js';

async function withHarness(fn) {
    const names = ['window', 'document', 'Alpine', 'localStorage'];
    const saved = names.map(name => Object.getOwnPropertyDescriptor(globalThis, name));
    let base, previous;
    try {
        let url;
        globalThis.window = { t: key => key, scrollY: 0, scrollTo() {}, location: { pathname: '/showcase', search: '' }, history: { replaceState(_s, _t, u) { url = u; } }, __SHOWCASE_CONFIG__: { items_per_page: 90 } };
        globalThis.document = { querySelector: () => null };
        globalThis.Alpine = { store: () => ({}) };
        globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
        base = await import('../state-base.js');
        const { stateActress } = await import('../state-actress.js');
        previous = [...base._actresses];
        const make = (overrides = {}) => Object.assign({}, stateBase(), stateActress(), overrides);
        function stateBase() { return base.stateBase.call({ $persist: obj => ({ as: () => obj }) }); }
        await fn({ base, make, getUrl: () => url });
    } finally {
        await new Promise(resolve => setTimeout(resolve, 30));
        if (previous) base._setActresses(previous);
        names.forEach((name, i) => saved[i] ? Object.defineProperty(globalThis, name, saved[i]) : delete globalThis[name]);
    }
}

const four = [
    { dim: 'age', op: 'range', value: '20', value2: '40' },
    { dim: 'height', op: '>=', value: '150', value2: null },
    { dim: 'cup', op: '=', value: 'C', value2: null },
    { dim: 'pick', op: undefined, value: '1', value2: null },
];

test('[T3-deserialize] 驗證並隔離壞條件', () => {
    assert.equal(typeof pills.deserializeActressPills, 'function');
    assert.deepEqual(pills.deserializeActressPills(null), []);
    const invalid = [null, { dim: 'bad', op: '=', value: '1' }, { dim: 'cup', op: 'range', value: 'A', value2: 'C' }, { dim: 'pick', value: '4' }, { dim: 'age', op: '=', value: 20 }];
    assert.deepEqual(pills.deserializeActressPills([...invalid, ...four, { dim: 'age', op: '=', value: '30' }]), [...four.slice(1), { dim: 'age', op: '=', value: '30', value2: null }]);
    assert.deepEqual(pills.deserializeActressPills([{ dim: 'age', op: 'range', value: '20', value2: '20' }]), [{ dim: 'age', op: 'range', value: '20', value2: '20' }]);
});

test('[T3-roundtrip] 四條件與第三頁經 JSON 往返', () => withHarness(({ base, make, getUrl }) => {
    base._setActresses(Array.from({ length: 250 }, (_, i) => ({ name: String(i), age: 30, height: '160cm', cup: 'C', user_rating: 1 })));
    const c = make({ actressPills: four, actressPage: 3 });
    c.saveState();
    const restored = make({ _persistedShowcase: JSON.parse(JSON.stringify(c._persistedShowcase)) });
    restored.restoreState();
    assert.deepEqual(restored.actressPills, four);
    restored.applyActressFilterAndSort();
    assert.equal(restored.actressPage, 3);
    assert.equal(restored.paginatedActresses.length, 70);
    assert.equal(getUrl(), '/showcase');
    const old = make({ _persistedShowcase: {}, actressPills: four, actressPage: 3 });
    old.restoreState();
    assert.deepEqual(old.actressPills, []);
    assert.equal(old.actressPage, 1);
}));

test('[T3-filter-persist] 新增及移除條件後保存', () => withHarness(({ make }) => {
    const c = make();
    c.addActressPill('age', '30');
    assert.deepEqual(c._persistedShowcase.actressPills, [{ dim: 'age', op: '=', value: '30', value2: null }]);
    c.removeActressPill('age', '30');
    assert.deepEqual(c._persistedShowcase.actressPills, []);
}));

test('[T3-page-persist] 翻頁後保存', () => withHarness(({ base, make }) => {
    base._setActresses(Array.from({ length: 250 }, (_, i) => ({ name: String(i) })));
    const c = make({ perPage: 90 });
    c.applyActressFilterAndSort();
    c.nextActressPage();
    assert.equal(c._persistedShowcase.actressPage, 2);
}));

test('[T3-scroll-top] 捲動後換條件回頂', () => withHarness(({ make }) => {
    let scrolled = false, captures = 0;
    window.scrollY = 100;
    window.scrollTo = (x, y) => { scrolled = x === 0 && y === 0; };
    window.ShowcaseAnimations = { captureFlipState() { captures++; } };
    const c = make({ showFavoriteActresses: true });
    c.addActressPill('age', '30');
    assert.equal(scrolled, true);
    assert.equal(captures, 0);
}));
