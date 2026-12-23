import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    SHOWCASE_PLACE_KEY,
    SEARCH_PLACE_KEY,
    readPlace,
    writePlace,
    usableShowcasePlace,
    saveShowcasePlace,
    usableSearchPlace,
    saveSearchPlace,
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
        seed: null,
        names: null,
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
        seed: null,
        names: null,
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
    assert.equal(usableShowcasePlace(rec, { ...base, random: true }), true);
    assert.equal(usableShowcasePlace(rec, { ...base, random: true, navType: 'reload' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, wall: 'actress' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, search: '?page=3' }), false);
    assert.equal(usableShowcasePlace(rec, { ...base, navType: 'reload', referrer: 'http://127.0.0.1:8000/showcase' }), true);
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

test('search_place_not_applied_to_other_query', () => {
    installMemorySessionStorage();
    saveSearchPlace({
        armed: true,
        query: 'q:SSIS',
        rects: [{ top: -300, height: 200 }, { top: -37, height: 200 }],
    });
    const rec = readPlace(SEARCH_PLACE_KEY);
    assert.deepEqual(rec, { query: 'q:SSIS', index: 1, top: -37 });
    const now = {
        query: 'q:SSIS',
        navType: 'navigate',
        referrer: 'http://127.0.0.1:8000/showcase',
        href: 'http://127.0.0.1:8000/search',
    };
    assert.equal(usableSearchPlace(rec, now), true);
    assert.equal(usableSearchPlace(rec, { ...now, query: 'q:IPX' }), false);
});
