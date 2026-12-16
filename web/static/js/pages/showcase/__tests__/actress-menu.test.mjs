import { test } from 'node:test';
import assert from 'node:assert/strict';
import { actressMenuItems } from '../lbx-logic.js';

test('test_actress_menu_items_truth_table', () => {
    const cases = [
        [{ isFavorite: false, favoriteMode: false, focalVisible: false, maskVisible: false }, []],
        [{ isFavorite: true, favoriteMode: false, focalVisible: true, maskVisible: false }, ['edit', 'focal']],
        [{ isFavorite: true, favoriteMode: true, focalVisible: true, maskVisible: false }, ['edit', 'focal', 'remove']],
        [{ isFavorite: true, favoriteMode: true, focalVisible: false, maskVisible: false }, ['edit', 'remove']],
        [{ isFavorite: true, favoriteMode: true, focalVisible: false, maskVisible: true }, []],
    ];
    for (const [input, expected] of cases) {
        assert.deepEqual(actressMenuItems(input).map((item) => item.id), expected);
    }
});
