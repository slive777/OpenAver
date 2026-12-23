import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    SHOWCASE_PLACE_KEY,
    readPlace,
    writePlace,
    usableShowcasePlace,
    saveShowcasePlace,
} from '../place-memory.js';

function installMemorySessionStorage() {
    const store = new Map();
    Object.defineProperty(globalThis, 'sessionStorage', {
        configurable: true,
        value: {
            getItem: (k) => (store.has(k) ? store.get(k) : null),
            setItem: (k, v) => { store.set(k, String(v)); },
            removeItem: (k) => { store.delete(k); },
        },
    });
    return store;
}

test('place_records_top_or_anchor', () => {
    installMemorySessionStorage();
    saveShowcasePlace({
        armed: true,
        actressWall: false,
        random: false,
        search: '?page=2',
        page: 2,
        paths: ['file:///a.mp4', 'file:///b.mp4'],
        rects: [{ top: 0, height: 200 }, { top: 220, height: 200 }],
    });
    assert.deepEqual(readPlace(SHOWCASE_PLACE_KEY), {
        wall: 'video',
        search: '?page=2',
        page: 2,
        atTop: true,
        anchor: null,
        top: 0,
    });

    saveShowcasePlace({
        armed: true,
        actressWall: false,
        random: false,
        search: '?page=2',
        page: 2,
        paths: ['file:///a.mp4', 'file:///b.mp4'],
        rects: [{ top: -120, height: 200 }, { top: -37, height: 200 }],
    });
    assert.deepEqual(readPlace(SHOWCASE_PLACE_KEY), {
        wall: 'video',
        search: '?page=2',
        page: 2,
        atTop: false,
        anchor: 'file:///b.mp4',
        top: -37,
    });
});

test('place_not_restored_when_it_should_start_over', () => {
    installMemorySessionStorage();
    const rec = { wall: 'video', search: '?page=2', page: 2, atTop: false, anchor: 'file:///b.mp4', top: -37 };
    const base = {
        wall: 'video',
        search: '',
        random: false,
        navType: 'navigate',
        referrer: 'http://127.0.0.1:8000/search',
        href: 'http://127.0.0.1:8000/showcase',
    };
    assert.equal(usableShowcasePlace(rec, base), true);
    assert.equal(usableShowcasePlace(rec, { ...base, referrer: 'http://127.0.0.1:8000/showcase' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, random: true }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, wall: 'actress' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, search: '?page=3' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, navType: 'reload', referrer: 'http://127.0.0.1:8000/showcase' }), true);

    writePlace(SHOWCASE_PLACE_KEY, rec);
    saveShowcasePlace({ armed: false, actressWall: true, random: false, search: '', page: 1, paths: [], rects: [] });
    assert.equal(readPlace(SHOWCASE_PLACE_KEY), null);

    writePlace(SHOWCASE_PLACE_KEY, rec);
    saveShowcasePlace({ armed: false, actressWall: false, random: true, search: '', page: 1, paths: [], rects: [] });
    assert.equal(readPlace(SHOWCASE_PLACE_KEY), null);
});

test('place_kept_until_wall_ready', () => {
    installMemorySessionStorage();
    const oldRec = { wall: 'video', search: '?page=2', page: 2, atTop: false, anchor: 'file:///b.mp4', top: -37 };
    writePlace(SHOWCASE_PLACE_KEY, oldRec);
    saveShowcasePlace({ armed: false, actressWall: false, random: false, search: '', page: 1, paths: [], rects: [] });
    assert.deepEqual(readPlace(SHOWCASE_PLACE_KEY), oldRec);

    saveShowcasePlace({ armed: true, actressWall: false, random: false, search: '', page: 1, paths: [], rects: [] });
    assert.equal(readPlace(SHOWCASE_PLACE_KEY), null);
});
