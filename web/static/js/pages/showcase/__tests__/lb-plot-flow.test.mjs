// TASK-187b-T5a／199a-T6：CD-187b-10 oracle 1–5（Esc 收浮層再關燈箱／過期讀取＋重載／翻譯鎖＋捕獲＋復原＋已是中文＋重翻來源）。
// 199a-T6：簡介常駐列＋浮層，沒有翻面；換片的 $watch 回呼（reset＋load）在 node 裡用 switchTo／reload 直接模擬。
// 組合 component 用 mergeState（保留 getter descriptor）。
// _filteredVideos 是 state-base 的 module singleton，每支測試 try/finally 清乾淨（FE-GUARD-13）。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;
globalThis.window.__SHOWCASE_TRANSLATE__ = { enabled: true };
globalThis.localStorage = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
globalThis.Alpine = globalThis.Alpine || {
    store: () => ({ toolbarOpen: false, showcaseHasSearch: false }),
};
globalThis.document = globalThis.document || {
    querySelector() { return null; },
    body: { classList: { add() {}, remove() {}, contains() { return false; } } },
};

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { stateLightbox } = await import('../state-lightbox.js');
const { stateLightboxPicker } = await import('../state-lightbox-picker.js');
const { stateLightboxMask } = await import('../state-lightbox-mask.js');
const { stateLightboxPlot } = await import('../state-lightbox-plot.js');
const { stateLightboxPop } = await import('../state-lightbox-pop.js');
const { mergeState } = await import('@/shared/merge-state.js');
const { _setFilteredVideos } = await import('../state-base.js');

function makeVideos() {
    return [
        { path: 'file:///C:/a.mp4', number: 'AAA-001', title: 'あいう', actresses: 'X, Y', has_plot: true },
        { path: 'file:///C:/b.mp4', number: 'BBB-002', title: 'えおか', actresses: '', has_plot: true },
    ];
}

function makeComponent(toasts) {
    return mergeState(stateLightbox(), stateLightboxPicker(), stateLightboxMask(), stateLightboxPlot(), stateLightboxPop(), {
        lightboxOpen: true,
        showFavoriteActresses: false,
        currentLightboxActress: null,
        lightboxIndex: 0,
        actressLightboxIndex: 0,
        similarModeOpen: false,
        similarModeMobileOpen: false,
        removeActressModalOpen: false,
        actressAddPanelOpen: false,
        _pickerOpen: false,
        rescrapeOpen: false,
        deleteVideoModalOpen: false,
        sampleGalleryOpen: false,
        _pillEditor: null,
        _releaseEditor: null,
        _maskVisible: false,
        $nextTick() {},
        $refs: {},
        _fetchLiveAliases() {},
        showToast(...args) { toasts.push(args); },
    });
}

// 依 URL＋method 分流的假 fetch：GET 無 body；每個請求回可手動放行的 Promise
function installFetch() {
    const calls = [];
    const pending = { translate: [], plotGet: [], plotPost: [] };
    const original = globalThis.fetch;
    globalThis.fetch = (url, opts) => {
        const method = (opts?.method || 'GET').toUpperCase();
        let kind;
        let body = null;
        if (url === '/api/translate') {
            kind = 'translate';
            body = JSON.parse(opts.body);
        } else if (typeof url === 'string' && url.startsWith('/api/showcase/video/plot?')) {
            kind = 'plotGet';
        } else if (url === '/api/showcase/video/plot' && method === 'POST') {
            kind = 'plotPost';
            body = JSON.parse(opts.body);
        } else {
            throw new Error(`unexpected fetch ${method} ${url}`);
        }
        calls.push({ url, method, kind, body });
        return new Promise((resolve) => {
            pending[kind].push((payload, ok = true) => resolve({
                ok,
                status: ok ? 200 : 500,
                json: async () => payload,
            }));
        });
    };
    return {
        calls,
        pending,
        flush() {
            for (const k of Object.keys(pending)) {
                for (const r of pending[k]) r({ success: true, skipped: true });
            }
        },
        count: (kind) => calls.filter((c) => c.kind === kind).length,
        restore() { globalThis.fetch = original; },
    };
}

const tick = () => new Promise((r) => setImmediate(r));

// 模擬 state-base 的路徑 $watch 回呼（node 不跑 Alpine）：換片 → reset → load
function switchTo(c, i) {
    c._setLightboxIndex(i);
    c._lbPlotReset();
    return c._lbPlotLoad();
}

function escEvent() {
    return {
        key: 'Escape',
        target: { tagName: 'DIV' },
        ctrlKey: false, altKey: false, shiftKey: false, metaKey: false,
        preventDefault() {}, stopPropagation() {},
    };
}

async function withEnv(fn) {
    const [A, B] = makeVideos();
    _setFilteredVideos([A, B]);
    const toasts = [];
    const c = makeComponent(toasts);
    c._setLightboxIndex(0);
    const f = installFetch();
    try {
        await fn({ A, B, c, f, toasts });
    } finally {
        f.flush();
        f.restore();
        _setFilteredVideos([]);
    }
}

test('test_esc_closes_plot_before_lightbox', async () => {
    await withEnv(async ({ c }) => {
        c.lbxPopOpen('plot', {}, { mode: 'click', anchorKey: 'plot' });
        assert.equal(c.lbxPop.kind, 'plot');
        let closeCount = 0;
        c.closeLightbox = () => { closeCount++; };

        c.handleKeydown(escEvent());
        assert.equal(c.lbxPop, null);
        assert.equal(closeCount, 0, 'Esc 先收簡介浮層，不呼叫 closeLightbox');

        c.handleKeydown(escEvent());
        assert.equal(closeCount, 1, '再按一次 Esc 才關燈箱');
    });
});

test('test_stale_read_and_reopen_reread', async () => {
    await withEnv(async ({ B, c, f }) => {
        // (i) A 的讀取掛起 → 換到 B（reset＋load）→ 先放行 B、再放行遲到的 A：現行 view 仍是 B
        const pA = c._lbPlotLoad();
        assert.equal(c._lbPlotView.loading, true);
        assert.equal(f.count('plotGet'), 1);

        const pB = switchTo(c, 1);
        assert.equal(f.count('plotGet'), 2);
        f.pending.plotGet[1]({
            success: true,
            plot: 'B內容',
            original_plot: '',
            has_original: false,
        });
        await pB;
        assert.equal(c._lbPlotView.plot, 'B內容');

        f.pending.plotGet[0]({
            success: true,
            plot: 'A舊內容',
            original_plot: '',
            has_original: false,
        });
        await pA;
        await tick();
        assert.equal(c._lbPlotView.plot, 'B內容', '過期讀取不得蓋掉現行 view');
        assert.equal(c._lbPlotView.path, B.path, '過期讀取不得改寫 path');
        assert.equal(c._lbPlotView.loading, false, '過期讀取不得改寫 loading');

        // (ii) 載入 X → 再載入（模擬 has_plot 補完後重載）→ 重載瞬間 loading 且不呈現 X → 放行 Y
        const pX = c._lbPlotLoad();
        f.pending.plotGet[2]({
            success: true,
            plot: '內容X',
            original_plot: '',
            has_original: false,
        });
        await pX;
        assert.equal(c._lbPlotView.plot, '內容X');

        const pY = c._lbPlotLoad();
        assert.equal(c._lbPlotView.loading, true, '重載瞬間 loading');
        assert.notEqual(c._lbPlotView.plot, '內容X', '重載瞬間不呈現舊內容 X');
        assert.equal(f.count('plotGet'), 4);

        f.pending.plotGet[3]({
            success: true,
            plot: '內容Y',
            original_plot: '',
            has_original: false,
        });
        await pY;
        assert.equal(c._lbPlotView.plot, '內容Y');
        assert.equal(c._lbPlotView.path, B.path);
    });
});

test('test_translate_lock_capture_undo', async () => {
    await withEnv(async ({ A, B, c, f, toasts }) => {
        // 先把 A 的簡介載入好
        const pLoad = c._lbPlotLoad();
        f.pending.plotGet[0]({
            success: true,
            plot: '日本語あらすじ',
            original_plot: '',
            has_original: false,
        });
        await pLoad;
        const viewA = c._lbPlotView;
        assert.equal(viewA.plot, '日本語あらすじ');

        // oracle 3：同一 tick 連按兩次 → translate／writeback 各 1
        const pTr = c.lbPlotTranslate();
        c.lbPlotTranslate(); // 同 tick，不可 await 中間
        assert.equal(f.count('translate'), 1);

        // 翻譯期間切到 B
        c._setLightboxIndex(1);
        assert.equal(c.currentLightboxVideo, B);
        // 模擬 $watch 切片重置（node 繞過 Alpine）
        c._lbPlotReset();
        const viewB = c._lbPlotView;

        f.pending.translate[0]({ success: true, result: '中文簡介A' });
        await tick();
        assert.equal(f.count('plotPost'), 1);
        f.pending.plotPost[0]({
            success: true,
            plot: '中文簡介A',
            original_plot: '日本語あらすじ',
            has_original: true,
        });
        await pTr;

        assert.equal(viewA.plot, '中文簡介A', '結果落在按下當下捕獲的 A view');
        assert.equal(viewA.original, '日本語あらすじ');
        assert.equal(viewB.plot, '', 'B 的 view 不變');
        assert.equal(f.count('translate'), 1);
        assert.equal(f.count('plotPost'), 1);

        // oracle 5：切到 B 並開 B 的簡介 → 按 A 的復原 → POST 仍是 A；B 的面不被覆蓋
        const pLoadB = c._lbPlotLoad();
        f.pending.plotGet[1]({
            success: true,
            plot: 'B片簡介',
            original_plot: '',
            has_original: false,
        });
        await pLoadB;
        assert.equal(c._lbPlotView.path, B.path);
        assert.equal(c._lbPlotView.plot, 'B片簡介');

        const undoToast = toasts.find((t) => t[0] === 'showcase.lightbox.plot_translate_done');
        assert.ok(undoToast, '翻譯成功 toast');
        assert.equal(undoToast[3].label, 'showcase.lightbox.plot_translate_undo');
        const undoP = undoToast[3].onClick();
        assert.deepEqual(f.calls.filter((x) => x.kind === 'plotPost').at(-1).body, {
            file_path: A.path,
            plot: '日本語あらすじ',
            original_plot: '',
        });
        f.pending.plotPost[1]({
            success: true,
            plot: '日本語あらすじ',
            original_plot: '',
            has_original: false,
        });
        await undoP;
        assert.equal(c._lbPlotView.path, B.path, '復原不得改寫現行 path');
        assert.equal(c._lbPlotView.plot, 'B片簡介', '復原不得把 A 的 snapshot 蓋到 B 的面');
        assert.notEqual(c._lbPlotView.plot, '日本語あらすじ');

        // oracle 4：譯文空白正規化後＝來源 → 寫回零呼叫、toast already_zh
        // 重新開 A、載入後翻譯回相同文字（僅頭尾／中間空白差異）
        const pReload = switchTo(c, 0);
        f.pending.plotGet[2]({
            success: true,
            plot: '同じ  内容',
            original_plot: '',
            has_original: false,
        });
        await pReload;
        const postBefore = f.count('plotPost');
        const pSame = c.lbPlotTranslate();
        f.pending.translate[1]({ success: true, result: ' 同じ 内容 ' });
        await pSame;
        assert.equal(f.count('plotPost'), postBefore, '正規化相等不寫回');
        const lastToast = toasts[toasts.length - 1];
        assert.equal(lastToast[0], 'showcase.lightbox.plot_already_zh');
        assert.equal(lastToast[1], 'info');

        // 重翻：載入有原文的片後直接按重新翻譯 → 來源必須是原文（不是譯文）；
        // 翻譯 await 期間再載入一次會就地清空 view.original
        // → 寫回 POST 的 original_plot 仍須是按下當下的原文（不可送 ""）
        const pHasOrig = c._lbPlotLoad();
        f.pending.plotGet[3]({
            success: true,
            plot: '中文譯文',
            original_plot: '原文あらすじ',
            has_original: true,
        });
        await pHasOrig;
        assert.equal(c._lbPlotView.hasOriginal, true);
        assert.equal(c._lbPlotView.original, '原文あらすじ');

        const pRe = c.lbPlotTranslate();
        assert.equal(f.count('translate'), 3);
        assert.equal(
            f.calls.filter((x) => x.kind === 'translate').at(-1).body.text,
            '原文あらすじ',
            '有原文時重新翻譯的來源是原文，不是已翻好的中文',
        );
        const pReopen = c._lbPlotLoad();
        assert.equal(c._lbPlotView.original, '', 'load 已把 view.original 清成空');
        assert.equal(c._lbPlotView.loading, true);

        f.pending.translate[2]({ success: true, result: '新中文譯文' });
        await tick();
        const rePost = f.calls.filter((x) => x.kind === 'plotPost').at(-1);
        assert.equal(rePost.body.original_plot, '原文あらすじ', '重翻寫回必須帶按下當下的原文');
        assert.equal(rePost.body.plot, '新中文譯文');
        f.pending.plotPost[2]({
            success: true,
            plot: '新中文譯文',
            original_plot: '原文あらすじ',
            has_original: true,
        });
        f.pending.plotGet[4]({
            success: true,
            plot: '中文譯文',
            original_plot: '原文あらすじ',
            has_original: true,
        });
        await pRe;
        await pReopen;
    });
});

test('test_lb_plot_translate_sends_kind_plot', async () => {
    await withEnv(async ({ c, f }) => {
        const pLoad = c._lbPlotLoad();
        f.pending.plotGet[0]({
            success: true,
            plot: '日本語あらすじ',
            original_plot: '',
            has_original: false,
        });
        await pLoad;

        const pTr = c.lbPlotTranslate();
        assert.equal(f.count('translate'), 1);
        const firstBody = f.calls.filter((x) => x.kind === 'translate').at(-1).body;
        assert.equal(firstBody.kind, 'plot');
        f.pending.translate[0]({ success: true, result: '中文簡介' });
        await tick();
        f.pending.plotPost[0]({
            success: true,
            plot: '中文簡介',
            original_plot: '日本語あらすじ',
            has_original: true,
        });
        await pTr;

        // 重新翻譯同樣送 kind:'plot'
        const pRe = c.lbPlotTranslate();
        assert.equal(f.count('translate'), 2);
        const reBody = f.calls.filter((x) => x.kind === 'translate').at(-1).body;
        assert.equal(reBody.kind, 'plot');
        assert.equal(reBody.text, '日本語あらすじ');
        f.pending.translate[1]({ success: true, result: '新中文' });
        await tick();
        f.pending.plotPost[1]({
            success: true,
            plot: '新中文',
            original_plot: '日本語あらすじ',
            has_original: true,
        });
        await pRe;
    });
});

test('test_lb_plot_translate_refusal_keeps_view', async () => {
    await withEnv(async ({ c, f, toasts }) => {
        const pLoad = c._lbPlotLoad();
        f.pending.plotGet[0]({
            success: true,
            plot: '日本語あらすじ',
            original_plot: '',
            has_original: false,
        });
        await pLoad;
        assert.equal(c._lbPlotView.plot, '日本語あらすじ');
        assert.equal(c._lbPlotView.original, '');

        const pTr = c.lbPlotTranslate();
        f.pending.translate[0]({ success: false, error: '翻譯失敗', reason: 'other' });
        await pTr;

        assert.equal(f.count('plotPost'), 0);
        assert.equal(c._lbPlotView.plot, '日本語あらすじ');
        assert.equal(c._lbPlotView.original, '');
        assert.equal(toasts.at(-1)[1], 'error');
    });
});

test('test_undo_ignored_while_retranslate_in_flight', async () => {
    await withEnv(async ({ A, c, f, toasts }) => {
        const pLoad = c._lbPlotLoad();
        f.pending.plotGet[0]({ success: true, plot: '日本語', original_plot: '', has_original: false });
        await pLoad;

        // 第一次翻譯完成 → 取得 6 秒復原 toast
        const p1 = c.lbPlotTranslate();
        f.pending.translate[0]({ success: true, result: '中文一' });
        await tick();
        f.pending.plotPost[0]({ success: true, plot: '中文一', original_plot: '日本語', has_original: true });
        await p1;
        const undoToast = toasts.find((t) => t[0] === 'showcase.lightbox.plot_translate_done');

        // 已有原文 → 重翻（翻譯請求掛起，鎖持有中）
        const p2 = c.lbPlotTranslate();
        assert.equal(f.count('translate'), 2);
        assert.equal(f.calls.filter((x) => x.kind === 'translate').at(-1).body.text, '日本語', '重翻來源是原文');

        // 此時點舊復原：不得送出第二個寫回 POST
        await undoToast[3].onClick();
        assert.equal(f.count('plotPost'), 1, '重翻 in-flight 時舊復原不送 POST');

        // 重翻照常完成；之後鎖已釋放，復原可用
        f.pending.translate[1]({ success: true, result: '中文二' });
        await tick();
        f.pending.plotPost[1]({ success: true, plot: '中文二', original_plot: '日本語', has_original: true });
        await p2;
        const undoP = undoToast[3].onClick();
        assert.equal(f.count('plotPost'), 3, '鎖釋放後復原可送出');
        f.pending.plotPost[2]({ success: true, plot: '日本語', original_plot: '', has_original: false });
        await undoP;
        assert.deepEqual(c._lbPlotInFlight, {}, '復原結束釋放鎖');
        assert.equal(A.path, c._lbPlotView.path);
    });
});

// 199a-T6 branch review P2：重刮成功走 refreshVideoData 的 patch 路徑（path 不變、$watch 不 fire）
// → 簡介 view 必須失效重讀；重刮前發出的舊 GET 不得寫進新 view（_lbPlotGen）。
test('test_refresh_video_data_patch_reloads_plot', async () => {
    const { _setAllVideos, _setVideos } = await import('../state-base.js');
    await withEnv(async ({ A, c, f }) => {
        _setAllVideos([A]);
        _setVideos([A]);
        try {
            // 載入 A 的舊簡介
            const p0 = c._lbPlotLoad();
            f.pending.plotGet[0]({ success: true, plot: '舊簡介', original_plot: '', has_original: false });
            await p0;
            assert.equal(c._lbPlotView.plot, '舊簡介');

            // 重刮前發出的讀取（掛起中）
            const pStale = c._lbPlotLoad();
            assert.equal(f.count('plotGet'), 2);
            const genBefore = c._lbPlotGen;

            // refreshVideoData 打的 /api/showcase/video 由包一層的 fetch 直接回新資料，其餘交給原 harness
            const baseFetch = globalThis.fetch;
            let nextHasPlot = true;
            globalThis.fetch = (url, opts) => {
                if (typeof url === 'string' && url.startsWith('/api/showcase/video?path=')) {
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async () => ({ success: true, video: { path: A.path, number: A.number, title: '新片名', actresses: A.actresses, has_plot: nextHasPlot } }),
                    });
                }
                return baseFetch(url, opts);
            };
            await c.refreshVideoData(A);
            await tick();

            assert.equal(A.title, '新片名', 'patch 路徑已就地改寫燈箱那片（path 不變）');
            assert.ok(c._lbPlotGen > genBefore, '簡介快取失效：世代遞增');
            assert.equal(f.count('plotGet'), 3, '重刮後重新讀一次簡介');

            // 先放行新讀取，再放行遲到的舊讀取
            f.pending.plotGet[2]({ success: true, plot: '新簡介', original_plot: '', has_original: false });
            await tick();
            assert.equal(c._lbPlotView.plot, '新簡介', '簡介列換成重刮後的內容');
            f.pending.plotGet[1]({ success: true, plot: '舊簡介（遲到）', original_plot: '', has_original: false });
            await pStale;
            await tick();
            assert.equal(c._lbPlotView.plot, '新簡介', '重刮前發出的舊讀取不得寫進新 view');
            assert.equal(c._lbPlotView.loading, false);

            // 重刮後來源沒有簡介（has_plot 變 false）：不再重讀，但舊 view 必須清掉、在途舊讀取不得寫回
            const pStale2 = c._lbPlotLoad();
            const staleIdx = f.count('plotGet') - 1;
            const gen2 = c._lbPlotGen;
            nextHasPlot = false;
            await c.refreshVideoData(A);
            await tick();
            assert.equal(A.has_plot, false);
            assert.ok(c._lbPlotGen > gen2, '沒有簡介時也要失效（丟掉在途舊讀取）');
            assert.equal(f.count('plotGet'), staleIdx + 1, '沒有簡介就不再打 plot API');
            assert.equal(c._lbPlotView.plot, '', '舊簡介已清掉');
            assert.equal(c._lbPlotView.path, '', 'view 回到空白，之後 has_plot 補完才會重讀');
            f.pending.plotGet[staleIdx]({ success: true, plot: '舊簡介（遲到２）', original_plot: '', has_original: false });
            await pStale2;
            await tick();
            assert.equal(c._lbPlotView.plot, '', '重刮前發出的舊讀取不得寫進清空後的 view');
        } finally {
            _setAllVideos([]);
            _setVideos([]);
        }
    });
});

// 199a-T6 branch review 修正 2：版本集合改變 → refreshVideoData 走 reload 分支（整牆重載換入新物件、path／has_plot 值不變，
// $watch 不 fire）→ 簡介一樣要失效重讀。_reloadWallKeepLightbox 本體在 state-videos.js，這裡以「換入同 path 新物件」的替身模擬。
test('test_refresh_video_data_reload_reloads_plot', async () => {
    const { _setAllVideos, _setVideos } = await import('../state-base.js');
    await withEnv(async ({ A, B, c, f }) => {
        _setAllVideos([A]);
        _setVideos([A]);
        try {
            const p0 = c._lbPlotLoad();
            f.pending.plotGet[0]({ success: true, plot: '舊簡介', original_plot: '', has_original: false });
            await p0;
            const pStale = c._lbPlotLoad();
            assert.equal(f.count('plotGet'), 2);
            const genBefore = c._lbPlotGen;

            const A2 = { ...A, title: '新片名' };
            let reloadCalls = 0;
            c._reloadWallKeepLightbox = async (anchor) => {
                reloadCalls++;
                assert.equal(anchor, A.path);
                _setFilteredVideos([A2, B]);
                c.currentLightboxVideo = A2;
            };
            const baseFetch = globalThis.fetch;
            globalThis.fetch = (url, opts) => {
                if (typeof url === 'string' && url.startsWith('/api/showcase/video?path=')) {
                    const second = { path: 'file:///C:/a-v2.mp4', number: A.number, title: '新片名', actresses: A.actresses, has_plot: true };
                    return Promise.resolve({
                        ok: true,
                        status: 200,
                        json: async () => ({
                            success: true,
                            video: { path: A.path, number: A.number, title: '新片名', actresses: A.actresses, has_plot: true, versions: [{ path: A.path, number: A.number, has_plot: true }, second] },
                        }),
                    });
                }
                return baseFetch(url, opts);
            };
            await c.refreshVideoData(A);
            await tick();

            assert.equal(reloadCalls, 1, '版本集合改變走 reload 分支');
            assert.equal(c.currentLightboxVideo.path, A.path, '燈箱仍停在同一個 path');
            assert.ok(c._lbPlotGen > genBefore, 'reload 分支也要失效：世代遞增');
            assert.equal(f.count('plotGet'), 3, 'reload 後重新讀一次簡介');

            f.pending.plotGet[2]({ success: true, plot: '新簡介', original_plot: '', has_original: false });
            await tick();
            assert.equal(c._lbPlotView.plot, '新簡介', '簡介列換成重刮後的內容');
            f.pending.plotGet[1]({ success: true, plot: '舊簡介（遲到）', original_plot: '', has_original: false });
            await pStale;
            await tick();
            assert.equal(c._lbPlotView.plot, '新簡介', '重載前發出的舊讀取不得寫進新 view');
        } finally {
            _setAllVideos([]);
            _setVideos([]);
        }
    });
});
