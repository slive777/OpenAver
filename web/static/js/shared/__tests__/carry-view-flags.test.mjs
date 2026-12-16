import { test } from 'node:test';
import assert from 'node:assert/strict';
import { carryViewFlags } from '../carry-view-flags.js';

const key = item => item.id;
const url = item => item.url;
const flags = ['requested', 'loaded', 'error'];
const old = [{ id: 'a', url: '/old', requested: true, loaded: true, error: true }];

test('same key and URL carries all flags', () => {
    const items = [{ id: 'a', url: '/old' }];
    carryViewFlags(old, items, key, url, flags);
    assert.deepEqual(items[0], { id: 'a', url: '/old', requested: true, loaded: true, error: true });
});
test('changed URL carries only requested', () => {
    const items = [{ id: 'a', url: '/new', loaded: false, error: false }];
    carryViewFlags(old, items, key, url, flags);
    assert.deepEqual(items[0], { id: 'a', url: '/new', requested: true, loaded: false, error: false });
});
test('new key carries nothing', () => {
    const items = [{ id: 'b', url: '/old' }];
    carryViewFlags(old, items, key, url, flags);
    assert.deepEqual(items[0], { id: 'b', url: '/old' });
});
test('empty old list carries nothing', () => {
    const items = [{ id: 'a', url: '/old' }];
    carryViewFlags([], items, key, url, flags);
    assert.deepEqual(items[0], { id: 'a', url: '/old' });
});
