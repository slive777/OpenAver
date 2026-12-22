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
        _syncPageState() {},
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
        if (url.includes('/video/refresh')) return res({ success: true });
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

test('PM4 會關: 合併後拆開（改路徑 / 更新）時關閉進階編輯視窗', async () => {
    // (a) 合併後改第 2 段路徑，重載後兩段拆開
    const c = await openEditOnP2();
    item = merged();
    wall = [merged(), { ...one(OTHER), number: 'O-9' }];
    await c.rereadAdvEditMedia();
    assert.deepEqual([c.currentLightboxVideo.path, c.advEditTarget().path, c.advEditOpen], [P1, P2, true]);

    wall = [one(P1), { ...one(P2B), number: 'Z-9' }];
    c.startAdvEditPath();
    c.advEditPathDraft = P2B;
    await c.submitAdvEditPath(true);
    assert.deepEqual([c.advEditOpen, c._advEditVideo, c._closed], [false, null, 0]);

    // (b) 合併後按「更新」（refreshVideoData 走 reload），重載後兩段拆開
    const d = await openEditOnP2();
    item = merged();
    wall = [merged(), { ...one(OTHER), number: 'O-9' }];
    await d.rereadAdvEditMedia();
    assert.deepEqual([d.currentLightboxVideo.path, d.advEditTarget().path, d.advEditOpen], [P1, P2, true]);

    item = { ...one(P2), number: 'Z-9' };
    wall = [one(P1), { ...one(P2), number: 'Z-9' }];
    await d.runAdvEditUpdate();
    assert.deepEqual([d.advEditOpen, d._advEditVideo, d._closed], [false, null, 0]);
});

test('PM4 不可誤關: 單檔改路徑／多版本改路徑／合併後重讀仍同一部 → 視窗保持開啟', async () => {
    // 單檔改路徑
    const P1B = 'file:///m/X-1_1b.mp4';
    setWall([one(P1)]);
    const s = comp(P1);
    s.openAdvEdit();
    await settle();
    s.advEditDataDraft = 'draft-single';
    wall = [one(P1B)];
    s.startAdvEditPath();
    s.advEditPathDraft = P1B;
    await s.submitAdvEditPath(true);
    assert.deepEqual([s.advEditOpen, s.advEditTarget().path, s.advEditDataDraft], [true, P1B, 'draft-single']);

    // 多版本（非分段）改路徑
    const work = { ...one(P1), versions: [one(P1), one(P2)] };
    setWall([work]);
    const mv = comp(P2);
    mv.openAdvEdit();
    await settle();
    mv.advEditDataDraft = 'draft-mv';
    wall = [{ ...one(P1), versions: [one(P1), one(P2B)] }];
    mv.startAdvEditPath();
    mv.advEditPathDraft = P2B;
    await mv.submitAdvEditPath(true);
    assert.deepEqual([mv.advEditOpen, mv.advEditTarget().path, mv.advEditDataDraft], [true, P2B, 'draft-mv']);

    // 合併後仍同一部（單純重讀）
    const m = await openEditOnP2();
    m.startAdvEditData('title');
    m.advEditDataDraft = 'draft-merged';
    item = merged();
    wall = [merged(), { ...one(OTHER), number: 'O-9' }];
    await m.rereadAdvEditMedia();
    assert.deepEqual([m.advEditOpen, m.currentLightboxVideo.path, m.advEditTarget().path, m.advEditDataDraft], [true, P1, P2, 'draft-merged']);
});

test('PM5: refreshVideoData 失敗（非 2xx / 例外）在進階編輯目標與燈箱不同時關窗；單檔或成功仍開著', async () => {
    const runFailMode = async (c, failMode) => {
        const prev = globalThis.fetch;
        globalThis.fetch = async (url) => {
            if (url.includes('/showcase/video?')) {
                if (failMode === 'http') return { ok: false, status: 500, json: async () => ({}) };
                if (failMode === 'throw') throw new Error('network down');
                if (failMode === 'bad_body') return res({ success: false });
            }
            return prev(url);
        };
        try {
            await c.refreshVideoData(c.advEditTarget());
        } finally {
            globalThis.fetch = prev;
        }
    };

    // 合併狀態（燈箱在 P1、視窗綁 P2）＋刷新失敗 → 視窗關閉
    for (const mode of ['http', 'throw', 'bad_body']) {
        const c = await openEditOnP2();
        item = merged();
        wall = [merged(), { ...one(OTHER), number: 'O-9' }];
        await c.rereadAdvEditMedia();
        assert.deepEqual([c.currentLightboxVideo.path, c.advEditTarget().path, c.advEditOpen], [P1, P2, true]);
        await runFailMode(c, mode);
        assert.deepEqual([c.advEditOpen, c._advEditVideo, c._closed], [false, null, 0], mode);
    }

    // 一般單檔＋刷新失敗 → 視窗仍開著、草稿還在
    setWall([one(P1)]);
    const s = comp(P1);
    s.openAdvEdit();
    await settle();
    s.advEditDataDraft = 'keep-draft';
    await runFailMode(s, 'http');
    assert.deepEqual([s.advEditOpen, s.advEditDataDraft], [true, 'keep-draft']);

    // 合併狀態＋刷新成功且仍同一部 → 視窗仍開著
    const ok = await openEditOnP2();
    item = merged();
    wall = [merged(), { ...one(OTHER), number: 'O-9' }];
    await ok.rereadAdvEditMedia();
    ok.advEditDataDraft = 'keep-merged';
    await ok.refreshVideoData(ok.advEditTarget());
    assert.deepEqual([ok.advEditOpen, ok.currentLightboxVideo.path, ok.advEditTarget().path, ok.advEditDataDraft], [true, P1, P2, 'keep-merged']);
});

test('PM6: 重載期間使用者切到別片（standalone / in-grid 被篩掉 / in-grid 正常 / 找不到）', async () => {
    // (a) standalone：切到 P2、重載後 P2 併入 P1 → 換新物件、仍 standalone、lightboxIndex 不動、不清 addingLbTag
    setWall([{ ...one(OTHER), number: 'O-9' }, one(P1), one(P2)]);
    const s = comp(OTHER);
    s.similarExitVideo = at(OTHER);
    s.lightboxIndex = -1;
    s.addingLbTag = true;
    const oldFetchVideos = () => {
        s.currentLightboxVideo = at(P2);
        s.similarExitVideo = at(P2);
        B._allVideos.splice(0, B._allVideos.length, ...[merged(), { ...one(OTHER), number: 'O-9' }].map((i) => normalizeWorkItem(structuredClone(i))));
        s._recomputeVisible();
    };
    s.fetchVideos = async () => { oldFetchVideos(); };
    await s._reloadWallKeepLightbox(OTHER, {});
    assert.equal(s.currentLightboxVideo.path, P1);
    assert.deepEqual(s.currentLightboxVideo.part_tokens, ['1', '2']);
    assert.equal(s.similarExitVideo, s.currentLightboxVideo);
    assert.equal(s.lightboxIndex, -1);
    assert.equal(s.addingLbTag, true);
    assert.equal(s._closed, 0);

    // (b) in-grid 被篩掉（j < 0）：換新物件並轉成 standalone、不清 addingLbTag
    setWall([{ ...one(OTHER), number: 'O-9' }, one(P1), one(P2)]);
    const f = comp(OTHER);
    f.addingLbTag = true;
    f.applyFilterAndSort = () => { B._setFilteredVideos(B._videos.filter((v) => v.path === OTHER)); };
    f.fetchVideos = async () => {
        f.currentLightboxVideo = at(P2);
        B._allVideos.splice(0, B._allVideos.length, ...[merged(), { ...one(OTHER), number: 'O-9' }].map((i) => normalizeWorkItem(structuredClone(i))));
        f._recomputeVisible();
    };
    await f._reloadWallKeepLightbox(OTHER, {});
    assert.equal(f.currentLightboxVideo.path, P1);
    assert.deepEqual(f.currentLightboxVideo.part_tokens, ['1', '2']);
    assert.equal(f.similarExitVideo, f.currentLightboxVideo);
    assert.equal(f.currentLightboxActress, null);
    assert.equal(f.addingLbTag, true);
    assert.equal(f._closed, 0);

    // (c) in-grid 正常（j >= 0）：換新物件並更新 lightboxIndex
    setWall([{ ...one(OTHER), number: 'O-9' }, one(P1), one(P2)]);
    const g = comp(OTHER);
    g.fetchVideos = async () => {
        g.currentLightboxVideo = at(P2);
        B._allVideos.splice(0, B._allVideos.length, ...[{ ...one(OTHER), number: 'O-9' }, merged()].map((i) => normalizeWorkItem(structuredClone(i))));
        g._recomputeVisible();
    };
    await g._reloadWallKeepLightbox(OTHER, {});
    assert.equal(g.currentLightboxVideo.path, P1);
    assert.equal(g.lightboxIndex, 1);
    assert.equal(g.similarExitVideo, null);
    assert.equal(g._closed, 0);

    // (d) 找不到（moved === null）：不動、不關燈箱
    setWall([{ ...one(OTHER), number: 'O-9' }, one(P1), one(P2)]);
    const m = comp(OTHER);
    const prevP2 = at(P2);
    m.fetchVideos = async () => {
        m.currentLightboxVideo = prevP2;
        B._allVideos.splice(0, B._allVideos.length, normalizeWorkItem(structuredClone({ ...one(OTHER), number: 'O-9' })));
        m._recomputeVisible();
    };
    await m._reloadWallKeepLightbox(OTHER, {});
    assert.equal(m.currentLightboxVideo, prevP2);
    assert.equal(m._closed, 0);
});
