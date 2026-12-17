// TASK-209b-T7a：女優燈箱片單封面 →「查看影片詳情」直跳影片燈箱；單部檢視守門。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const savedStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
let stateLightbox;
try {
    globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
    ({ stateLightbox } = await import('../state-lightbox.js'));
} finally {
    if (savedStorage) Object.defineProperty(globalThis, 'localStorage', savedStorage);
    else delete globalThis.localStorage;
}
const { stateLightboxPicker } = await import('../state-lightbox-picker.js');
const { stateLightboxMask } = await import('../state-lightbox-mask.js');
const { stateActress } = await import('../state-actress.js');
const savedWindow = Object.getOwnPropertyDescriptor(globalThis, 'window');
let stateVideos;
try {
    globalThis.window = {};
    ({ stateVideos } = await import('../state-videos.js'));
} finally {
    if (savedWindow) Object.defineProperty(globalThis, 'window', savedWindow);
    else delete globalThis.window;
}
const { stateLightboxAp } = await import('../state-lightbox-ap.js');
const {
    _videos, _setVideos, _setVideosReady, _filteredVideos, _setFilteredVideos,
    _filteredActresses, _setFilteredActresses,
} = await import('../state-base.js');

function snapshotDescriptor(key) {
    return Object.getOwnPropertyDescriptor(globalThis, key);
}

function restoreDescriptor(key, descriptor) {
    if (descriptor) Object.defineProperty(globalThis, key, descriptor);
    else delete globalThis[key];
}

function keydown(c, key) {
    c.handleKeydown({
        key,
        target: { tagName: 'DIV' },
        ctrlKey: false, altKey: false, shiftKey: false, metaKey: false,
        preventDefault() {}, stopPropagation() {},
    });
}

function swipe(c, { fromX, toX }) {
    c._lbTouchStartX = fromX;
    c._lbTouchStartY = 400;
    c._lbTouchEnd({ changedTouches: [{ clientX: toX, clientY: 405 }] });
}

function finish(c) {
    if (!c) return;
    clearTimeout(c.lightboxCloseTimer);
    c.lightboxCloseTimer = null;
    c._lightboxGeneration++;
}

function withHarness(run) {
    const saved = {
        window: snapshotDescriptor('window'),
        document: snapshotDescriptor('document'),
        CSS: snapshotDescriptor('CSS'),
        fetch: snapshotDescriptor('fetch'),
        gsap: snapshotDescriptor('gsap'),
    };
    const prevVideos = _videos.slice();
    const prevFiltered = _filteredVideos.slice();
    const prevActresses = _filteredActresses.slice();
    const ghostCalls = [];
    const focusCalls = [];
    const closeBtn = { focus: () => focusCalls.push(1) };
    const root = {
        style: { removeProperty() {} },
        classList: { add() {}, remove() {} },
        querySelector: (selector) => {
            if (selector === '.lightbox-cover img') {
                return { src: 'cover.jpg', getBoundingClientRect: () => ({ width: 100, height: 150 }) };
            }
            if (selector === '.lightbox-close') return closeBtn;
            return null;
        },
        addEventListener() {},
        removeEventListener() {},
    };
    let c;
    try {
        globalThis.window = {
            GhostFly: { playLightboxToGrid: (...args) => ghostCalls.push(args) },
            ShowcaseAnimations: {
                killPickStarTweens() {},
                killGhosts() {},
            },
        };
        globalThis.document = {
            body: { classList: { add() {}, remove() {}, contains() { return false; } } },
            querySelector(selector) {
                if (selector === '.showcase-lightbox:not(.wishlist-lightbox)') return root;
                if (selector === '.showcase-lightbox') return root;
                if (selector === '.showcase-lightbox .lightbox-close') return closeBtn;
                if (selector === '[data-flip-id="actress:A"]') return { id: 'actress-card' };
                return null;
            },
        };
        globalThis.CSS = { escape: (value) => value };
        globalThis.fetch = async () => ({ ok: false });

        const vDefault = {
            path: 'file:///C:/m1.mp4', number: 'MMM-001', title: 'Default',
            actresses: 'A', release_date: '2021-01-01',
        };
        const vAlt = {
            path: 'file:///C:/m1b.mp4', number: 'MMM-001', title: 'Alt',
            actresses: 'A', release_date: '2021-01-01',
        };
        vDefault._versions = [vDefault, vAlt];
        vAlt._versions = vDefault._versions;
        const vOther = {
            path: 'file:///C:/other.mp4', number: 'OTH-001', title: 'Other',
            actresses: 'A', release_date: '2022-01-01',
        };
        _setVideosReady(true);
        _setVideos([vDefault, vOther]);
        _setFilteredVideos([vDefault, vOther]);
        _setFilteredActresses([{ name: 'A' }, { name: 'B' }]);

        const counts = { nextActress: 0, prevActress: 0 };
        c = Object.assign({}, stateLightbox(), stateLightboxPicker(), stateLightboxMask(), stateActress(), stateLightboxAp(), {
            lightboxOpen: true,
            showFavoriteActresses: true,
            currentLightboxActress: { name: 'A' },
            actressLightboxSource: 'grid',
            actressLightboxIndex: 0,
            lightboxIndex: -1,
            currentLightboxVideo: null,
            similarExitVideo: null,
            similarModeOpen: false,
            similarModeMobileOpen: false,
            removeActressModalOpen: false,
            _pickerOpen: false,
            rescrapeOpen: false,
            deleteVideoModalOpen: false,
            sampleGalleryOpen: false,
            advEditOpen: false,
            _maskVisible: false,
            _lightboxAnimating: false,
            addingLbTag: false,
            lbxPop: null,
            $refs: {},
            $nextTick: (fn) => fn(),
            _navBlockedByFocalEdit: () => false,
            _resetMask() {},
            _closePicker() {},
            _refreshLbFullBlurUp() {},
            _refreshLbActorAges() {},
            _refreshActressPhotoLoaded() {},
            _fetchLiveAliases() {},
            _pickHasInFlight: () => false,
            _pickFilterStale: () => false,
            _actressPickHasInFlight: () => false,
            applyFilterAndSort() {},
            applyActressFilterAndSort() {},
            nextActressLightbox() { counts.nextActress++; },
            prevActressLightbox() { counts.prevActress++; },
        });
        run({ c, counts, ghostCalls, focusCalls, videos: { vDefault, vAlt, vOther } });
    } finally {
        finish(c);
        _setVideos(prevVideos);
        _setVideosReady(false);
        _setFilteredVideos(prevFiltered);
        _setFilteredActresses(prevActresses);
        for (const [key, descriptor] of Object.entries(saved)) restoreDescriptor(key, descriptor);
    }
}

test('[T7a-jump-open] 封面預覽按查看影片詳情 → 切成該部影片燈箱', () => withHarness(({ c, focusCalls, videos }) => {
    const { vDefault, vAlt } = videos;
    // 多版本：封面是非預設版本，仍須開到 _videos 那一格
    c.lbxApCover = {
        path: vAlt.path, number: vAlt.number, title: vAlt.title,
        cover_url: '', cover_full_url: '', auto_focal: null, crop_mode: null,
    };
    c.lbxApCoverShown = true;
    c.actressLightboxIndex = 0;
    c.currentLightboxActress = { name: 'A' };

    c.lbxApOpenVideoLightbox();

    assert.equal(c.currentLightboxVideo, vDefault, 'currentLightboxVideo === _videos[i]');
    assert.equal(c.currentLightboxVideo, _videos[0]);
    assert.equal(c.currentLightboxActress, null);
    assert.equal(c.actressLightboxIndex, -1);
    assert.equal(c.lightboxIndex, -1);
    assert.equal(c.lbxApCover, null);
    assert.equal(c.showFavoriteActresses, true);
    assert.equal(c.similarExitVideo, c.currentLightboxVideo);
    assert.ok(focusCalls.length >= 1, '$nextTick 後 .lightbox-close 須 focus()');

    // 預設版本封面同樣開到同一格
    c.currentLightboxActress = { name: 'A' };
    c.actressLightboxIndex = 0;
    c.actressLightboxSource = 'grid';
    c.lbxApCover = {
        path: vDefault.path, number: vDefault.number, title: vDefault.title,
        cover_url: '', cover_full_url: '', auto_focal: null, crop_mode: null,
    };
    c.lbxApCoverShown = true;
    c.currentLightboxVideo = null;
    c.similarExitVideo = null;
    c.lbxApOpenVideoLightbox();
    assert.equal(c.currentLightboxVideo, vDefault);
}));

test('[T7a-jump-refuse] 片被藏起／動畫中／對焦編輯中 → 無動作', () => withHarness(({ c, videos }) => {
    const { vDefault, vOther } = videos;
    const snapshot = () => ({
        actress: c.currentLightboxActress,
        actressIdx: c.actressLightboxIndex,
        cover: c.lbxApCover,
        video: c.currentLightboxVideo,
        similar: c.similarExitVideo,
        lightboxIndex: c.lightboxIndex,
    });

    // 1) 封面那部片已不在 _videos
    c.lbxApCover = {
        path: 'file:///C:/gone.mp4', number: 'GONE-001', title: 'Gone',
        cover_url: '', cover_full_url: '', auto_focal: null, crop_mode: null,
    };
    c.currentLightboxActress = { name: 'A' };
    c.actressLightboxIndex = 0;
    const beforeGone = snapshot();
    c.lbxApOpenVideoLightbox();
    assert.deepEqual(snapshot(), beforeGone, '找不到作品 → 全不變');

    // 2) 動畫中
    c.lbxApCover = {
        path: vDefault.path, number: vDefault.number, title: vDefault.title,
        cover_url: '', cover_full_url: '', auto_focal: null, crop_mode: null,
    };
    c._lightboxAnimating = true;
    const beforeAnim = snapshot();
    c.lbxApOpenVideoLightbox();
    assert.deepEqual(snapshot(), beforeAnim, '動畫中 → 全不變');
    c._lightboxAnimating = false;

    // 3) 對焦編輯中
    c._navBlockedByFocalEdit = () => true;
    const beforeFocal = snapshot();
    c.lbxApOpenVideoLightbox();
    assert.deepEqual(snapshot(), beforeFocal, '對焦編輯中 → 全不變');
    c._navBlockedByFocalEdit = () => false;

    //  sanity：可見片仍在庫（避免 harness 把庫清空）
    assert.equal(_videos.includes(vDefault) || _videos.some((w) => w.path === vDefault.path), true);
    assert.equal(_videos.some((w) => w.path === vOther.path), true);
}));

test('[T7a-single-view-noop] 跳進影片燈箱後 ←／→ 不換片（含 similarExitVideo=null 反例）', () => withHarness(({ c, videos }) => {
    const { vDefault } = videos;

    function assertNoop(label) {
        assert.equal(c.hasVisiblePrev(), false, `${label}: hasVisiblePrev`);
        assert.equal(c.hasVisibleNext(), false, `${label}: hasVisibleNext`);
        const beforeIdx = c.lightboxIndex;
        const beforeVideo = c.currentLightboxVideo;
        keydown(c, 'ArrowLeft');
        keydown(c, 'ArrowRight');
        assert.equal(c.lightboxIndex, beforeIdx, `${label}: lightboxIndex 不變`);
        assert.equal(c.currentLightboxVideo, beforeVideo, `${label}: currentLightboxVideo 不變`);
        console.log(`[T7a-single-view-noop] ${label}: similarExitVideo=`, c.similarExitVideo === null ? 'null' : 'set',
            'hasVisiblePrev=', c.hasVisiblePrev(), 'hasVisibleNext=', c.hasVisibleNext(),
            'lightboxIndex=', c.lightboxIndex);
    }

    // 段一：similarExitVideo 有值（正常跳轉後）
    c.showFavoriteActresses = true;
    c.currentLightboxActress = null;
    c.actressLightboxIndex = -1;
    c.lightboxIndex = -1;
    c.currentLightboxVideo = vDefault;
    c.similarExitVideo = vDefault;
    assertNoop('similarExitVideo set');

    // 段二：人為清成 null（反例 oracle，必留）
    c.similarExitVideo = null;
    assert.equal(c.similarExitVideo, null);
    assertNoop('similarExitVideo = null');
    assert.equal(c.lightboxIndex, -1, 'null 反例：ArrowRight 後 lightboxIndex 仍 -1');
}));

test('[T7a-touch-swipe] 影片燈箱左右滑不換女優也不換片', () => withHarness(({ c, counts, videos }) => {
    const { vDefault } = videos;
    c.showFavoriteActresses = true;
    c.currentLightboxActress = null;
    c.actressLightboxIndex = -1;
    c.lightboxIndex = -1;
    c.currentLightboxVideo = vDefault;
    c.similarExitVideo = vDefault;

    swipe(c, { fromX: 300, toX: 100 }); // 左滑 → next
    swipe(c, { fromX: 100, toX: 300 }); // 右滑 → prev

    assert.equal(counts.nextActress, 0);
    assert.equal(counts.prevActress, 0);
    assert.equal(c.currentLightboxVideo, vDefault);
    assert.equal(c.lightboxIndex, -1);
}));

test('[T7a-close-to-wall] 跳進的影片燈箱關閉直接回女優牆、不飛女優卡', () => withHarness(({ c, ghostCalls, videos }) => {
    const { vDefault } = videos;

    // S 狀態：含 actressLightboxIndex 殘留 0、similarExitVideo === null
    c.showFavoriteActresses = true;
    c.currentLightboxActress = null;
    c.actressLightboxIndex = 0;
    c.lightboxIndex = -1;
    c.currentLightboxVideo = vDefault;
    c.similarExitVideo = null;
    c.lightboxOpen = true;

    c.closeLightbox();

    assert.equal(ghostCalls.length, 0, 'playLightboxToGrid 0 次');
    assert.equal(c.similarExitVideo, null);
    assert.equal(c.showFavoriteActresses, true);
    assert.equal(c.lightboxOpen, false);

    // Esc：從 S 狀態走影片分支直接關
    ghostCalls.length = 0;
    c.lightboxOpen = true;
    c.showFavoriteActresses = true;
    c.currentLightboxActress = null;
    c.actressLightboxIndex = 0;
    c.lightboxIndex = -1;
    c.currentLightboxVideo = vDefault;
    c.similarExitVideo = null;
    c._maskVisible = false;
    c.lbxPop = null;
    c.addingLbTag = false;
    keydown(c, 'Escape');
    assert.equal(c.lightboxOpen, false, 'Esc 走影片分支直接關');
    assert.equal(ghostCalls.length, 0, 'Esc 關閉也不飛');
    assert.equal(c.showFavoriteActresses, true);
}));

function setupT7b(c, video, pills = []) {
    Object.assign(c, stateVideos(), {
        showFavoriteActresses: true, currentLightboxActress: null, actressLightboxIndex: -1,
        currentLightboxVideo: video, similarExitVideo: video, actressLightboxSource: 'grid',
        lightboxOpen: true, pills, search: '', saveCalls: 0, heroCalls: 0,
        _teardownPillEditors() {}, saveState() { this.saveCalls++; },
        _animateFilter() { this.saveState(); }, _reconcileHeroCard() { this.heroCalls++; },
    });
}

test('[T7b-meta-switch] 標籤切換影片牆', () => withHarness(({ c, videos }) => {
    setupT7b(c, videos.vDefault);
    const scrollFlags = [];
    window.scrollTo = (x, y) => { assert.deepEqual([x, y], [0, 0]); scrollFlags.push(c.showFavoriteActresses); };
    c.searchFromMetadata('NTR', 'tag');
    assert.equal(c.showFavoriteActresses, false);
    assert.equal(c.lightboxOpen, false);
    assert.equal(c.similarExitVideo, null);
    assert.equal(c.actressLightboxSource, null);
    assert.ok(c.pills.some(p => p.dim === 'tag' && p.value === 'NTR'));
    assert.deepEqual(scrollFlags, [true]);
    console.log('[T7b-meta-switch] showFavoriteActresses=false, pill=tag, scroll flag=true');
    setupT7b(c, videos.vDefault);
    c.showFavoriteActresses = false;
    scrollFlags.length = 0;
    c.searchFromMetadata('NTR', 'tag');
    assert.equal(scrollFlags.length, 0);
}));

test('[221c-T2-1] searchFromMetadata 重置表', () => withHarness(({ c, videos }) => {
    window.scrollTo = () => {};
    const oldPill = { dim: 'tag', value: '水手服' };
    function assertFreshOne(dim, value) {
        assert.equal(c.search, '');
        assert.equal(c.pills.length, 1);
        assert.equal(c.pills[0].dim, dim);
        if (dim === 'release') {
            assert.equal(c.pills[0].op, '=');
            assert.equal(c.pills[0].value, value);
        } else if (dim === 'resolution') {
            assert.equal(c.pills[0].op, '=');
            assert.equal(c.pills[0].value, value);
        } else {
            assert.equal(c.pills[0].value, value);
        }
        assert.notEqual(c.pills, oldPillArr);
    }
    // 切牆＋有效點擊（tag／actress／發售日／解析度）→ 只剩一枚、search 空
    let oldPillArr;
    for (const [value, dim, expectVal] of [
        ['NTR', 'tag', 'NTR'],
        ['三上悠亞', 'actress', '三上悠亞'],
        ['2023-05-12', 'release', '2023-05'],
        ['4K', 'resolution', '4K'],
    ]) {
        oldPillArr = [oldPill];
        setupT7b(c, videos.vDefault, oldPillArr);
        c.search = '手打字';
        c.searchFromMetadata(value, dim);
        assert.equal(c.showFavoriteActresses, false);
        assertFreshOne(dim, expectVal);
    }
    // 舊條件已有同一枚 NTR（另帶水手服＋手打字）→ 只剩 NTR
    oldPillArr = [{ dim: 'tag', value: '水手服' }, { dim: 'tag', value: 'NTR' }];
    setupT7b(c, videos.vDefault, oldPillArr);
    c.search = '手打字';
    c.searchFromMetadata('NTR', 'tag');
    assert.equal(c.search, '');
    assert.equal(c.pills.length, 1);
    assert.equal(c.pills[0].dim, 'tag');
    assert.equal(c.pills[0].value, 'NTR');
    assert.notEqual(c.pills, oldPillArr);
    // 無效發售日／無效解析度／空值 → 原狀不變（同陣列物件）且走 dup 分支
    for (const [value, dim] of [['not-a-date', 'release'], ['Bogus', 'resolution'], ['', 'tag']]) {
        oldPillArr = [{ dim: 'tag', value: '水手服' }];
        setupT7b(c, videos.vDefault, oldPillArr);
        c.search = '手打字';
        c.searchFromMetadata(value, dim);
        assert.equal(c.pills, oldPillArr, `${dim}/${value} 應保留同一陣列`);
        assert.deepEqual(c.pills, [{ dim: 'tag', value: '水手服' }]);
        assert.equal(c.search, '手打字');
        assert.equal(c.saveCalls, 1);
        assert.equal(c.heroCalls, 1);
    }
    // 影片牆內點 → 不重置（舊 pill 仍在；T1 折疊可另加 keyword）
    oldPillArr = [{ dim: 'tag', value: '水手服' }];
    setupT7b(c, videos.vDefault, oldPillArr);
    c.showFavoriteActresses = false;
    c.search = '手打字';
    c.searchFromMetadata('NTR', 'tag');
    assert.ok(c.pills.some(p => p.dim === 'tag' && p.value === '水手服'), '影片牆內點不得清舊 pill');
    assert.ok(c.pills.some(p => p.dim === 'tag' && p.value === 'NTR'));
    assert.ok(c.pills.length >= 2, '不重置時不得只剩被點的那一枚');
}));

test('[T7b-clickthrough] 暗幕外女優卡關閉時飛回', () => withHarness(({ c, videos, ghostCalls }) => {
    const query = document.querySelector.bind(document);
    document.querySelector = (selector) => selector === '[data-flip-id="actress:B"]' ? { id: 'B' } : query(selector);
    c.getCurrentFilteredActressIndex = (index) => index;
    for (const index of [0, 1]) {
        setupT7b(c, videos.vDefault);
        ghostCalls.length = 0;
        c.openActressLightbox(index);
        assert.equal(c.currentLightboxActress, _filteredActresses[index]);
        assert.equal(c.similarExitVideo, null);
        assert.equal(c.currentLightboxVideo, null);
        c.closeLightbox();
        assert.equal(ghostCalls.length, 1);
    }
}));
