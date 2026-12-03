import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { sha1Hex, computeSourcesHash, applyForgetToList, mergeServerDirectories, interpretForgetResponse } from '../forget-folder-logic.js';

const HASH_VECTORS = [
    {
        sources: [{ path: '/影片/收藏', readonly: true }, { path: 'D:\\Media\\' }],
        mappings: { '/mnt/影片': 'Z:\\影片' },
        mode: 'off',
        sha1: 'f10cc95b68777968a6c31ca02feb85b3c90e9228',
    },
    {
        sources: [{ path: '/media' }],
        mappings: {},
        mode: 'jellyfin',
        sha1: '5989038fdff69bfa1ebf2166f2bca61713a8da10',
    },
];

test('hash vectors match Python', (t) => {
    const python = readFileSync('tests/unit/test_folder_forget.py', 'utf8');
    for (const v of HASH_VECTORS) {
        assert.ok(python.includes(v.sha1));
        const actual = computeSourcesHash(v.sources, v.mappings, v.mode);
        t.diagnostic(`HASH_VECTORS: ${actual}`);
        assert.equal(actual, v.sha1);
    }
    for (const [value, hash] of [['', 'da39a3ee5e6b4b0d3255bfef95601890afd80709'], ['abc', 'a9993e364706816aba3e25717850c26c9cd0d89d'], ['abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq', '84983e441c3bd26ebaae4aa1f95129e5e54670f1']]) { const actual = sha1Hex(value); t.diagnostic(`sha1: ${actual}`); assert.equal(actual, hash); }
});

test('applyForgetToList routes by action', () => {
    const dirs = [{ path: '/a', readonly: false }, { path: '/new', readonly: false }];
    const snapshot = JSON.stringify([dirs[0]]);
    const toggled = applyForgetToList(dirs, snapshot, { path: '/new', action: 'readonly_on', forgotten: false });
    assert.equal(toggled.directories.length, 2);
    assert.equal(toggled.directories[1].readonly, true);
    assert.equal(toggled.snapshotStr, snapshot);
    const removed = applyForgetToList(dirs, snapshot, { path: '/a', action: 'remove', forgotten: true });
    assert.deepEqual(removed.directories, [dirs[1]]);
    assert.equal(removed.snapshotStr, '[]');
    for (const reason of ['shared_by_other_source', 'is_link_or_outside', 'incomplete']) {
        const result = interpretForgetResponse({ success: true, forgotten: true, kept_output: reason }, { path: '/a', action: 'remove' });
        assert.ok(result.toasts.some(t => t.key.endsWith(reason) && t.params.folder === '/a'));
    }
});

test('stale merge keeps unsaved edits', () => {
    const before = [{ path: '/a', readonly: false }, { path: '/b', readonly: false }];
    const local = [{ path: '/a', readonly: true }, { path: '/new', readonly: false }];
    const server = [{ path: '/a', readonly: false }, { path: '/b', readonly: true }, { path: '/c', readonly: false }];
    const merged = mergeServerDirectories(local, JSON.stringify(before), server);
    assert.deepEqual(merged.directories, [local[0], local[1], server[2]]);
    assert.equal(merged.snapshotStr, JSON.stringify(server));
});
