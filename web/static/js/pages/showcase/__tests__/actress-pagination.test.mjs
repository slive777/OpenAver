import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,n){return n(s.startsWith('@/') ? ${JSON.stringify(root)}+s.slice(2).replace(/^showcase\\//,'pages/showcase/') : s,c)}`)}`, import.meta.url);

async function withHarness(fn) {
    const names = ['window', 'document', 'Alpine', 'localStorage'];
    const saved = names.map((name) => Object.getOwnPropertyDescriptor(globalThis, name));
    try {
        globalThis.window = { t: (key) => key, scrollTo() {}, addEventListener() {}, removeEventListener() {} };
        globalThis.document = { querySelector: () => null, body: { classList: { add() {}, remove() {} } } };
        globalThis.Alpine = { store: () => ({}) };
        globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
        const { stateActress } = await import('../state-actress.js');
        const base = await import('../state-base.js');
        const { stateLightbox } = await import('../state-lightbox.js');
        const c = Object.assign({}, stateActress(), stateLightbox(), {
            perPage: 90, actressPills: [], actressSearch: '', actressSort: 'name', actressOrder: 'asc',
            showFavoriteActresses: true, page: 2, totalPages: 4, mode: 'grid',
            saveState() {}, _sortWithFlip(fn) { fn(); }, _getActiveGrid: () => null,
        });
        await fn(c, base);
    } finally {
        names.forEach((name, i) => saved[i] ? Object.defineProperty(globalThis, name, saved[i]) : delete globalThis[name]);
    }
}
const list = (n) => Array.from({ length: n }, (_, i) => ({ name: String(i).padStart(3, '0') }));

test('[T4-slice] 每頁切片與全部的上限', () => withHarness((c, b) => {
    b._setActresses(list(130)); c.applyActressFilterAndSort();
    assert.equal(c.paginatedActresses.length, 90); assert.equal(c.actressTotalPages, 2);
    c.perPage = 0; c.applyActressFilterAndSort();
    assert.equal(c.paginatedActresses.length, 120); assert.equal(c.actressTotalPages, 2);
}));
test('[T4-keep-page] 背景刷新保留頁碼', () => withHarness((c, b) => {
    b._setActresses(list(250)); c.applyActressFilterAndSort(); c.actressPage = 3;
    c.applyActressFilterAndSort(); assert.equal(c.actressPage, 3); assert.equal(c.paginatedActresses.length, 70);
}));
test('[T4-clamp-last] 刪除末頁後退回末頁', () => withHarness((c, b) => {
    b._setActresses(list(181)); c.applyActressFilterAndSort(); c.actressPage = 3;
    b._setActresses(list(180)); c.applyActressFilterAndSort();
    assert.equal(c.actressPage, 2); assert.equal(c.paginatedActresses.length, 90);
    b._setActresses([]); c.applyActressFilterAndSort(); assert.equal(c.actressPage, 1); assert.equal(c.actressTotalPages, 1);
}));
test('[T4-reset-on-filter] 搜尋、排序和篩選回首頁', () => withHarness((c, b) => {
    b._setActresses(list(250)); c.applyActressFilterAndSort();
    for (const action of [() => c.onActressSearchChange(), () => c.toggleActressOrder(), () => c.addActressPill('age', '20')]) {
        c.actressPage = 3; action(); assert.equal(c.actressPage, 1);
    }
}));
test('[T4-cross-page-index] 第二頁開啟正確女優', () => withHarness((c, b) => {
    b._setActresses(list(130)); c.applyActressFilterAndSort(); c.actressPage = 2;
    let index; c._setActressLightboxIndex = (i) => { index = i; c.currentLightboxActress = b._filteredActresses[i]; };
    c._fetchLiveAliases = () => {}; c.openActressLightbox(4);
    assert.equal(index, 94); assert.equal(c.currentLightboxActress.name, '094');
}));
test('[T4-key-wheel] 鍵盤與橫向滾輪只翻女優頁', () => withHarness((c) => {
    let actress = 0, video = 0;
    Object.assign(c, { actressPage: 1, actressTotalPages: 2, nextActressPage() { actress++; }, nextPage() { video++; } });
    const key = { key: 'ArrowRight', target: { tagName: 'BODY' }, preventDefault() {}, stopPropagation() {} };
    c.handleKeydown(key); assert.equal(actress, 1); assert.equal(video, 0); assert.equal(c.page, 2);
    c.handleWheel({ deltaX: 200, deltaY: 0, target: { closest: () => null }, preventDefault() {} });
    assert.equal(actress, 2); assert.equal(video, 0);
    c.actressPage = 2; c.handleKeydown(key);
    let prevented = false; c.handleWheel({ deltaX: 200, deltaY: 0, target: { closest: () => null }, preventDefault() { prevented = true; } });
    assert.equal(actress, 2); assert.equal(prevented, false);
}));
