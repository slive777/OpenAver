// TASK-233b-T4：影片牆多選分片行為測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { _setFilteredVideos, _setVideosReady } = await import('../state-base.js');
const { stateWallSelect } = await import('../state-wall-select.js');

const vids = ['a', 'b', 'c', 'd', 'e'].map((k) => ({ path: `file:///C:/${k}.mp4` }));

function makeComp(page, filteredCount = vids.length) {
    return Object.assign({}, stateWallSelect(), {
        search: '',
        _appliedSearch: '',
        _heroCardReconcilePending: false,
        showFavoriteActresses: false,
        paginatedVideos: page,
        filteredCount,
    });
}

function makeClick(path, shiftKey = false) {
    const card = path ? { getAttribute: (n) => (n === 'data-wall-path' ? path : null) } : null;
    return {
        shiftKey,
        defaultPrevented: false,
        stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
        target: {
            closest(sel) {
                if (sel === '[data-wall-path]') return card;
                if (sel === '.hero-card') return null;
                return null;
            },
        },
    };
}

test('wallselect_all_is_whole_filter', () => {
    try {
        _setFilteredVideos(vids);
        _setVideosReady(true);
        const c = makeComp(vids.slice(0, 2), vids.length);
        c.msSelectPage();
        assert.equal(c.msActive, true);
        assert.equal(c.msCount, 2);
        assert.equal(c.msShowSelectAll(), true);
        c.msSelectAll();
        assert.equal(c.msCount, 5);
        assert.equal(c.msShowSelectAll(), false);
    } finally {
        _setFilteredVideos([]);
        _setVideosReady(false);
    }
});

test('wallselect_uncheck_last_leaves', () => {
    try {
        _setFilteredVideos(vids.slice(0, 2));
        _setVideosReady(true);
        const c = makeComp(vids.slice(0, 2), 2);
        c.sortOpen = true;
        c.modeOpen = true;
        assert.equal(c.msEnter(), true);
        assert.equal(c.sortOpen, false);
        assert.equal(c.modeOpen, false);
        assert.equal(c.msActive, true);
        assert.equal(c.msCount, 0);
        const e1 = makeClick(vids[0].path);
        c.wallSelectClickCapture(e1);
        assert.equal(e1.defaultPrevented, true);
        assert.equal(e1.stopped, true);
        assert.equal(c.msCount, 1);
        assert.equal(c.msActive, true);
        const ref = c.msMarks;
        const e2 = makeClick(vids[0].path);
        c.wallSelectClickCapture(e2);
        assert.equal(e2.defaultPrevented, true);
        assert.equal(e2.stopped, true);
        assert.equal(c.msCount, 0);
        assert.equal(c.msActive, false);
        assert.equal(c.msMarks, ref);
    } finally {
        _setFilteredVideos([]);
        _setVideosReady(false);
    }
});

test('wallselect_shift_stays_in_page', () => {
    try {
        _setFilteredVideos(vids);
        _setVideosReady(true);
        const c = makeComp(vids.slice(0, 3), vids.length);
        assert.equal(c.msEnter(vids[0].path), true);
        assert.equal(c.msActive, true);
        c.wallSelectClickCapture(makeClick(vids[2].path, true));
        assert.equal(c.msCount, 3);
        assert.equal(!!c.msMarks[vids[1].path], true);
        assert.equal(!!c.msMarks[vids[3].path], false);
        c.paginatedVideos = vids.slice(3, 5);
        c.wallSelectClickCapture(makeClick(vids[4].path, true));
        assert.equal(c.msCount, 4);
        assert.equal(!!c.msMarks[vids[4].path], true);
        assert.equal(!!c.msMarks[vids[3].path], false);
    } finally {
        _setFilteredVideos([]);
        _setVideosReady(false);
    }
});
