import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,n){return n(s.startsWith('@/') ? ${JSON.stringify(root)}+s.slice(2).replace(/^showcase\\//,'pages/showcase/') : s,c)}`)}`, import.meta.url);

async function withHarness(prefix, fn) {
    const names = ['window', 'document', 'Alpine', 'localStorage'];
    const saved = names.map(name => Object.getOwnPropertyDescriptor(globalThis, name));
    const random = Math.random;
    let base, previous, loaded;
    try {
        globalThis.window = { t: key => key, scrollY: 0, scrollTo() {}, location: { pathname: '/showcase', search: '' }, history: { replaceState() {} }, __SHOWCASE_CONFIG__: { items_per_page: 90 } };
        globalThis.document = { querySelector: () => null };
        globalThis.Alpine = { store: () => ({}) };
        globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
        base = await import('../state-base.js');
        const { stateActress } = await import('../state-actress.js');
        previous = [...base._actresses]; loaded = base._actressesLoaded;
        const rows = Array.from({ length: 250 }, (_, i) => ({ name: `${prefix}-${String(i).padStart(3, '0')}` }));
        base._setActresses(rows); base._setActressesLoaded(true);
        const c = Object.assign({}, base.stateBase.call({ $persist: obj => ({ as: () => obj }) }), stateActress(), { actressSort: 'random', perPage: 90, _sortWithFlip: fn => fn() });
        await fn({ base, c, rows });
    } finally {
        Math.random = random;
        if (previous) { base._setActresses(previous); base._setActressesLoaded(loaded); }
        names.forEach((name, i) => saved[i] ? Object.defineProperty(globalThis, name, saved[i]) : delete globalThis[name]);
    }
}
const page = c => c.paginatedActresses.map(a => a.name);
const all = c => { const result = []; for (let i = 1; i <= 3; i++) { c.actressPage = i; c.updateActressPagination(); result.push(...page(c)); } return result; };

test('[T4-random-stable] 翻頁及刷新保持順序', () => withHarness('stable', ({ c }) => {
    let seed = 12345;
    Math.random = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 0x100000000; };
    c.onActressSortChange();
    const before = all(c);
    c.actressPage = 2; c.updateActressPagination(); const second = page(c);
    c.applyActressFilterAndSort(); assert.deepEqual(page(c), second);
    c._refreshActressDerived(); assert.deepEqual(page(c), second);
    assert.deepEqual(all(c), before);
    assert.equal(new Set(before).size, 250);
    assert.notDeepEqual(before, [...before].sort());
}));

test('[T4-random-reshuffle] 再選隨機重新洗牌', () => withHarness('reshuffle', ({ c }) => {
    Math.random = () => 0; c.onActressSortChange(); const before = all(c);
    Math.random = () => 0.999; c.onActressSortChange();
    assert.notDeepEqual(all(c), before);
}));

test('[T4-random-new-member] 新收藏不改舊人順序', () => withHarness('new-member', ({ base, c, rows }) => {
    Math.random = () => 0; c.onActressSortChange(); const before = all(c);
    base._setActresses([...rows, { name: 'new-member-extra' }]);
    c.applyActressFilterAndSort();
    const after = all(c);
    assert.equal(after.length, 251);
    assert.equal(new Set(after).size, 251);
    assert.deepEqual(after.filter(name => name !== 'new-member-extra'), before);
}));
