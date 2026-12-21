/**
 * PM3（226b）：開著燈箱／進階編輯時分段合併的兩條不變式。
 *  I1 檔案層讀寫的 path 恆等於開窗那個檔；改路徑成功後跟著換綁；關窗清掉。
 *  I2 整牆重載（_reloadWallKeepLightbox）後，燈箱停在含使用者現在開著那個檔的版本。
 */
import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.Alpine = { store: () => ({}) };
globalThis.document = {
    querySelector() { return null; },
    body: { classList: { add() {}, remove() {}, contains() { return false; } } },
};
register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { stateLightbox } = await import('../state-lightbox.js');
const { stateVideos } = await import('../state-videos.js');
const { stateAdvEdit } = await import('../state-adv-edit.js');
const { stateAdvEditData } = await import('../state-adv-edit-data.js');
const { stateLightboxVersions } = await import('../state-lightbox-versions.js');
const { mergeState } = await import('@/shared/merge-state.js');
const { normalizeWorkItem, versionsOf, holdsFile } = await import('../work-versions.js');
const B = await import('../state-base.js');

const P1 = 'file:///m/X-1_1.mp4';
const P2 = 'file:///m/X-1_2.mp4';
const P2B = 'file:///m/X-1_2b.mp4';
const OTHER = 'file:///m/O-9.mp4';
const one = (path) => ({ path, number: 'X-1', title: path, part_tokens: [], versions: [] });
const merged = () => ({ ...one(P1), part_tokens: ['1', '2'], member_sig: 's', member_paths: [P1, P2] });

let wall, item, posts, realFetch;
const res = (body) => ({ ok: true, status: 200, json: async () => body });
function setWall(items) {
    wall = items;
    B._allVideos.splice(0, B._allVideos.length, ...items.map((i) => normalizeWorkItem(structuredClone(i))));
    B._videos.splice(0, B._videos.length, ...B._allVideos);
    B._setFilteredVideos(B._videos);
}
const at = (path) => B._videos.flatMap(versionsOf).find((v) => v.path === path);
const settle = () => new Promise((r) => setTimeout(r, 0));

function comp(path) {
    const c = mergeState(stateLightbox(), stateVideos(), stateAdvEdit(), stateAdvEditData(), stateLightboxVersions(), {
        page: 1, paginatedVideos: [], pills: [], lightboxOpen: true, similarExitVideo: null, _closed: 0, toasts: [], $refs: {},
        $nextTick() {},
        _recomputeVisible() { B._videos.splice(0, B._videos.length, ...B._allVideos); },
        applyFilterAndSort() { B._setFilteredVideos(B._videos); },
        updatePagination() {},
        closeLightbox() { this._closed++; this.lightboxOpen = false; this.closeAdvEdit(); },
        showToast(m) { this.toasts.push(m); },
    });
    for (const k of ['_refreshLbFullBlurUp', '_refreshLbActorAges', '_lbPlotRefreshAfterDataChange', '_navBlockedByFocalEdit']) c[k] = () => {};
    c.currentLightboxVideo = at(path);
    c.lightboxIndex = 0;
    return c;
}

async function openEditOnP2() {
    setWall([one(P1), one(P2), { ...one(OTHER), number: 'O-9' }]);
    const c = comp(P2);
    c.openAdvEdit();
    await settle();
    c.advEditFiles = () => ({ canReread: true, canRegen: true, canRegenThumb: true });
    return c;
}

beforeEach(() => {
    posts = [];
    realFetch = globalThis.fetch;
    globalThis.fetch = async (url, opt) => {
        const body = opt?.body ? JSON.parse(opt.body) : null;
        if (body) posts.push([url.split('/').pop(), body.path]);
        if (url.includes('/edit-data')) return res({ success: true, state: 'ok', values: { title: 'T', maker: '' }, tags: [] });
        if (url.includes('/video/files')) return res({ success: true, readonly: false, state: 'ok', media: null });
        if (url.includes('/reprobe')) return res({ success: true, status: 'ok' });
        if (url.includes('/edit-field')) return res({ success: true, values: { title: 'NEW' }, tags: [] });
        if (url.includes('/repath')) return res({ success: true, path: body.new_path, name_changed: true });
        if (url.includes('/showcase/videos')) return res({ success: true, videos: structuredClone(wall) });
        if (url.includes('/showcase/video?')) return res({ success: true, video: structuredClone(item) });
        throw new Error('unexpected ' + url);
    };
});
afterEach(() => { globalThis.fetch = realFetch; setWall([]); });

test('I1: 開第 2 段進階編輯 → 重讀合併 → 燈箱移到第 1 段 → 檔案層讀寫仍是第 2 段；關窗重開才換綁', async () => {
    const c = await openEditOnP2();
    c.startAdvEditData('title');
    c.advEditDataDraft = '我改的片名';
    item = merged();
    wall = [merged(), { ...one(OTHER), number: 'O-9' }];
    await c.rereadAdvEditMedia();
    assert.deepEqual([c.currentLightboxVideo.path, c._closed, c.advEditOpen, c.advEditDataDraft], [P1, 0, true, '我改的片名']);
    await c.confirmAdvEditData();
    assert.deepEqual(posts.filter((p) => p[0] === 'edit-field'), [['edit-field', P2]]);
    assert.equal(c.advEditDataValue('title'), 'NEW');
    await c.regenAdvEditPoster();
    await c.regenAdvEditThumb();
    await c.runAdvEditUpdate();
    assert.deepEqual([...new Set(posts.map((p) => p[1]))], [P2]);
    c.closeAdvEdit();
    assert.equal(c._advEditVideo, null);
    c.openAdvEdit();
    await settle();
    assert.equal(c.advEditTarget().path, P1);
});

test('I1 換綁: 改路徑成功後 _advEditVideo 換成新 path，燈箱停在含它的合併卡', async () => {
    const c = await openEditOnP2();
    item = merged();
    wall = [{ ...merged(), member_paths: [P1, P2B] }];
    c.startAdvEditPath();
    c.advEditPathDraft = P2B;
    await c.submitAdvEditPath(true);
    assert.deepEqual(posts.filter((p) => p[0] === 'repath'), [['repath', P2]]);
    assert.deepEqual([c.currentLightboxVideo.path, c._closed, c.advEditTarget().path], [P1, 0, P2B]);
});

test('I2: 背景併段重載後，燈箱停在含開窗那個檔的版本且索引跟著對', async () => {
    setWall([{ ...one(OTHER), number: 'O-9' }, one(P1), one(P2)]);
    const c = comp(P2);
    item = { ...one(OTHER), number: 'Q-1' };
    wall = [merged(), item];
    await c._reloadWallKeepLightbox(OTHER, {});
    assert.deepEqual([c.currentLightboxVideo.path, c.lightboxIndex, c._closed], [P1, 0, 0]);
});

test('holdsFile: 單檔 part_tokens 為空時不看殘留的 member_paths', () => {
    const staleSingle = { path: P1, part_tokens: [], member_paths: [P1, P2] };
    assert.equal(holdsFile(staleSingle, P1), true);
    assert.equal(holdsFile(staleSingle, P2), false);
    const group = { path: P1, part_tokens: ['1', '2'], member_paths: [P1, P2] };
    assert.equal(holdsFile(group, P2), true);
});
