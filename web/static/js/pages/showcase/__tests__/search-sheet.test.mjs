import { test } from 'node:test';
import assert from 'node:assert/strict';
import { stateSearchSheet } from '../state-search-sheet.js';

function makeInput(value = '') {
    const calls = { focus: [], select: 0 };
    return {
        value,
        calls,
        focus(opts) { calls.focus.push(opts); },
        select() { calls.select += 1; },
    };
}

test('openSearchSheet focuses the current wall input synchronously', () => {
    const videoInput = makeInput('abc');
    const actressInput = makeInput('');
    const ctx = Object.assign(stateSearchSheet(), {
        showFavoriteActresses: false,
        $refs: { videoSearchInput: videoInput, actressSearchInput: actressInput },
        $nextTick: () => {},
    });

    ctx.openSearchSheet();
    assert.equal(videoInput.calls.focus.length, 1);
    assert.deepEqual(videoInput.calls.focus[0], { preventScroll: true });
    assert.equal(videoInput.calls.select, 1);
    assert.equal(actressInput.calls.focus.length, 0);
    assert.equal(actressInput.calls.select, 0);

    const videoInput2 = makeInput('abc');
    const actressInput2 = makeInput('');
    const ctx2 = Object.assign(stateSearchSheet(), {
        showFavoriteActresses: true,
        $refs: { videoSearchInput: videoInput2, actressSearchInput: actressInput2 },
        $nextTick: () => {},
    });

    ctx2.openSearchSheet();
    assert.equal(actressInput2.calls.focus.length, 1);
    assert.deepEqual(actressInput2.calls.focus[0], { preventScroll: true });
    assert.equal(actressInput2.calls.select, 0);
    assert.equal(videoInput2.calls.focus.length, 0);
});
