// TASK-213a-T3：燈箱預抓目標純函式（方向／邊界）。

import { test } from 'node:test';
import assert from 'node:assert/strict';

const { lbPrefetchTarget } = await import('../lbx-logic.js');

const vids = (urls) => urls.map((cover_full_url, i) => ({ path: '/v' + i, cover_full_url }));

test('test_prefetch_target_follows_direction', () => {
    const videos = vids(['a.jpg', 'b.jpg', 'c.jpg']);
    assert.equal(lbPrefetchTarget(videos, 1, 'next'), 'c.jpg');
    assert.equal(lbPrefetchTarget(videos, 1, 'prev'), 'a.jpg');
});

test('test_prefetch_target_null_at_edges_or_without_url', () => {
    const videos = vids(['a.jpg', 'b.jpg', null]);
    assert.equal(lbPrefetchTarget(videos, 2, 'next'), null);
    assert.equal(lbPrefetchTarget(videos, 0, 'prev'), null);
    assert.equal(lbPrefetchTarget(videos, -1, 'next'), null);
    assert.equal(lbPrefetchTarget(videos, 1, 'next'), null);
});
