// TASK-233b-T2：影片牆右鍵選單殼（經由 stateWallMenu() 方法驗證）。
// 全域 stub 在每支測試內設，並在 finally 還原，避免 --test-isolation=none 互相覆寫。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);

const { stateWallMenu } = await import('../state-wall-menu.js');

const VIDEO_PATH = 'file:///C:/a.mp4';

function withGlobals(selection, fn) {
    const prevWindow = globalThis.window;
    const prevDoc = globalThis.document;
    const prevGetSel = prevWindow?.getSelection;
    globalThis.window = globalThis;
    globalThis.window.getSelection = () => selection;
    globalThis.document = {
        ...(prevDoc || {}),
        documentElement: { clientWidth: 1280, clientHeight: 800 },
        querySelector: () => null,
    };
    try {
        fn();
    } finally {
        if (prevDoc === undefined) delete globalThis.document;
        else globalThis.document = prevDoc;
        if (prevWindow === undefined) delete globalThis.window;
        else {
            globalThis.window = prevWindow;
            if (prevGetSel === undefined) delete globalThis.window.getSelection;
            else globalThis.window.getSelection = prevGetSel;
        }
    }
}

function makeTarget({ cardPath = VIDEO_PATH, matches = [] } = {}) {
    const matched = new Set(matches);
    const card = cardPath ? {
        getAttribute(name) { return name === 'data-wall-path' ? cardPath : null; },
    } : null;
    return {
        closest(sel) {
            if (sel === '[data-wall-path]') return card;
            for (const m of matched) {
                if (sel.includes(m)) return this;
            }
            return null;
        },
        getBoundingClientRect() {
            return { left: 100, top: 100, right: 200, bottom: 200 };
        },
    };
}

function makeEvent({ target, button = 2, shiftKey = false, ctrlKey = false, pointerType = 'mouse', clientX = 120, clientY = 140 } = {}) {
    return {
        target,
        button,
        shiftKey,
        ctrlKey,
        pointerType,
        clientX,
        clientY,
        defaultPrevented: false,
        stopped: false,
        preventDefault() { this.defaultPrevented = true; },
        stopPropagation() { this.stopped = true; },
    };
}

function makeComp(overrides = {}) {
    return Object.assign({}, stateWallMenu(), {
        showFavoriteActresses: false,
        lightboxOpen: false,
        sampleGalleryOpen: false,
        similarModeOpen: false,
        similarModeMobileOpen: false,
        rescrapeOpen: false,
        removeActressModalOpen: false,
        deleteVideoModalOpen: false,
        actressAddPanelOpen: false,
        _pickerOpen: false,
        advEditOpen: false,
        actressEditOpen: false,
        paginatedVideos: [{ path: VIDEO_PATH, number: 'AAA-001' }],
        $refs: {},
        $nextTick() {},
    }, overrides);
}

test('wallmenu_yield_native', () => {
    withGlobals(null, () => {
        const cardTarget = makeTarget();

        // 對照組：一般滑鼠右鍵影片卡片必須被攔截並開啟選單
        const base = makeComp();
        const baseEv = makeEvent({ target: cardTarget });
        base.wallMenuContextMenu(baseEv);
        assert.equal(baseEv.defaultPrevented, true, '對照組：一般右鍵卡片應 preventDefault');
        assert.ok(base.wallMenu, '對照組：一般右鍵卡片應開啟 wallMenu');

        // Shift + 右鍵
        const shiftComp = makeComp();
        const shiftEv = makeEvent({ target: cardTarget, shiftKey: true, button: 2 });
        shiftComp.wallMenuContextMenu(shiftEv);
        assert.equal(shiftEv.defaultPrevented, false, 'Shift+右鍵應讓位給系統選單');
        assert.equal(shiftComp.wallMenu, null, 'Shift+右鍵不應開啟 wallMenu');

        // Shift + Ctrl + 點按
        const shiftCtrlComp = makeComp();
        const shiftCtrlEv = makeEvent({ target: cardTarget, shiftKey: true, ctrlKey: true, button: 0 });
        shiftCtrlComp.wallMenuContextMenu(shiftCtrlEv);
        assert.equal(shiftCtrlEv.defaultPrevented, false, 'Shift+Ctrl+點按應讓位給系統選單');
        assert.equal(shiftCtrlComp.wallMenu, null, 'Shift+Ctrl+點按不應開啟 wallMenu');
        const nextClick = makeEvent({ target: cardTarget, button: 0 });
        shiftCtrlComp.wallMenuClickCapture(nextClick);
        assert.equal(nextClick.defaultPrevented, false, 'Shift+Ctrl+點按後的下一下點擊不應被吃掉');

        // 輸入框
        const inputComp = makeComp();
        const inputEv = makeEvent({ target: makeTarget({ matches: ['input'] }) });
        inputComp.wallMenuContextMenu(inputEv);
        assert.equal(inputEv.defaultPrevented, false, '輸入框內右鍵應讓位給系統選單');
        assert.equal(inputComp.wallMenu, null, '輸入框內右鍵不應開啟 wallMenu');

        // 選字上（先 mousedown 命中選取區 rect）
        withGlobals({
            isCollapsed: false,
            toString: () => 'AAA-001',
            getRangeAt: () => ({
                getClientRects: () => [{ left: 100, top: 100, right: 200, bottom: 160 }],
            }),
            removeAllRanges() {},
        }, () => {
            const selComp = makeComp();
            selComp.wallMenuMouseDown(makeEvent({ target: cardTarget, clientX: 120, clientY: 140 }));
            const selEv = makeEvent({ target: cardTarget, clientX: 120, clientY: 140 });
            selComp.wallMenuContextMenu(selEv);
            assert.equal(selEv.defaultPrevented, false, '選字上右鍵應讓位給系統選單');
            assert.equal(selComp.wallMenu, null, '選字上右鍵不應開啟 wallMenu');
        });

        // 彈窗開啟中（燈箱）
        const modalComp = makeComp({ lightboxOpen: true });
        const modalEv = makeEvent({ target: cardTarget });
        modalComp.wallMenuContextMenu(modalEv);
        assert.equal(modalEv.defaultPrevented, false, '燈箱開啟時右鍵應讓位給系統選單');
        assert.equal(modalComp.wallMenu, null, '燈箱開啟時不應開啟 wallMenu');

        // 女優牆
        const actressComp = makeComp({ showFavoriteActresses: true });
        const actressEv = makeEvent({ target: cardTarget });
        actressComp.wallMenuContextMenu(actressEv);
        assert.equal(actressEv.defaultPrevented, false, '女優牆右鍵應讓位給系統選單');
        assert.equal(actressComp.wallMenu, null, '女優牆不應開啟 wallMenu');

        // 搜尋列等外框
        const chromeComp = makeComp();
        const chromeEv = makeEvent({ target: makeTarget({ matches: ['.showcase-toolbar'] }) });
        chromeComp.wallMenuContextMenu(chromeEv);
        assert.equal(chromeEv.defaultPrevented, false, '工具列內右鍵應讓位給系統選單');
        assert.equal(chromeComp.wallMenu, null, '工具列內右鍵不應開啟 wallMenu');
    });
});

test('wallmenu_touch_no_menu', () => {
    withGlobals(null, () => {
        const cardTarget = makeTarget();

        // 對照組：滑鼠右鍵應開啟選單
        const base = makeComp();
        const baseEv = makeEvent({ target: cardTarget, pointerType: 'mouse' });
        base.wallMenuContextMenu(baseEv);
        assert.equal(baseEv.defaultPrevented, true, '對照組：滑鼠右鍵應 preventDefault');
        assert.ok(base.wallMenu, '對照組：滑鼠右鍵應開啟 wallMenu');

        // contextmenu 直接帶 pointerType: 'touch'
        const touchComp = makeComp();
        const touchEv = makeEvent({ target: cardTarget, pointerType: 'touch' });
        touchComp.wallMenuContextMenu(touchEv);
        assert.equal(touchEv.defaultPrevented, true, '觸控長按應攔截系統選單');
        assert.equal(touchComp.wallMenu, null, '觸控長按不應開啟桌面右鍵選單');

        // contextmenu 沒帶 pointerType，靠前一次 pointerdown
        const fallbackComp = makeComp();
        fallbackComp.wallMenuPointerDown(makeEvent({ target: cardTarget, button: 0, pointerType: 'touch' }));
        const fallbackEv = makeEvent({ target: cardTarget, pointerType: '' });
        fallbackComp.wallMenuContextMenu(fallbackEv);
        assert.equal(fallbackEv.defaultPrevented, true, '未帶 pointerType 時應沿用上次 touch pointerdown 並攔截');
        assert.equal(fallbackComp.wallMenu, null, '未帶 pointerType 且上次為 touch 時不應開啟選單');
    });
});

test('wallmenu_ctrl_click_eats_once', () => {
    withGlobals(null, () => {
        const cardTarget = makeTarget();
        const c = makeComp();

        // Mac Ctrl+點按：pointerdown → contextmenu → click（第一次被吃）→ click（第二次放行）
        c.wallMenuPointerDown(makeEvent({ target: cardTarget, button: 0, pointerType: 'mouse', ctrlKey: true }));
        const ctxEv = makeEvent({ target: cardTarget, button: 0, pointerType: 'mouse', ctrlKey: true });
        c.wallMenuContextMenu(ctxEv);
        assert.equal(ctxEv.defaultPrevented, true, 'Ctrl+點按應攔截系統選單');
        assert.ok(c.wallMenu, 'Ctrl+點按應開啟 wallMenu');

        const firstClick = makeEvent({ target: cardTarget, button: 0 });
        c.wallMenuClickCapture(firstClick);
        assert.equal(firstClick.defaultPrevented, true, '緊接 Ctrl+點按的第一下 click 必須被 preventDefault');
        assert.equal(firstClick.stopped, true, '緊接 Ctrl+點按的第一下 click 必須被 stopPropagation');

        const secondClick = makeEvent({ target: cardTarget, button: 0 });
        c.wallMenuClickCapture(secondClick);
        assert.equal(secondClick.defaultPrevented, false, '第二次 click 不應再被吃掉');
        assert.equal(secondClick.stopped, false, '第二次 click 不應再被阻斷');
    });
});

function makeLbxTarget({
    inLightbox = true,
    inContent = true,
    inPop = false,
    inStillsStage = false,
    inEditable = false,
    moreBtn = { getAttribute: (n) => (n === 'data-lbx-anchor' ? 'menu' : null) },
} = {}) {
    const lbEl = inLightbox ? {
        querySelector(sel) {
            return sel === '[data-lbx-anchor="menu"], [data-lbx-anchor="actressMenu"]' ? moreBtn : null;
        },
    } : null;
    return {
        closest(sel) {
            if (sel === '.showcase-lightbox') return lbEl;
            if (sel === '.lightbox-content, .lbx-pop') return (inContent || inPop) ? {} : null;
            if (sel === '.lbx-stills-stage') return inStillsStage ? {} : null;
            if (sel === '.lbx-pop') return inPop ? {} : null;
            if (sel.includes('input')) return inEditable ? {} : null;
            return null;
        },
    };
}

function makeLbxComp(overrides = {}) {
    const opened = [];
    const comp = makeComp({
        lightboxOpen: true,
        _maskVisible: false,
        lbxPop: null,
        lbxPopOpen(kind, el, opts) {
            opened.push({ kind, el, opts });
        },
        ...overrides,
    });
    return { comp, opened };
}

test('test_lbx_contextmenu_leaves_native_places_alone', () => {
    withGlobals(null, () => {
        const moreBtn = { getAttribute: (n) => (n === 'data-lbx-anchor' ? 'menu' : null) };

        // 正向控制：燈箱內容上右鍵應 preventDefault 並呼叫 lbxPopOpen
        const base = makeLbxComp();
        const baseEv = makeEvent({ target: makeLbxTarget({ moreBtn }) });
        base.comp.wallMenuContextMenu(baseEv);
        assert.equal(baseEv.defaultPrevented, true, '正向控制：燈箱內容右鍵應 preventDefault');
        assert.equal(base.opened.length, 1, '正向控制：燈箱內容右鍵應呼叫 lbxPopOpen');
        assert.equal(base.opened[0].kind, 'menu');
        assert.equal(base.opened[0].el, moreBtn);
        assert.deepEqual(base.opened[0].opts, { mode: 'click', anchorKey: 'menu', point: { x: 120, y: 140 } });

        // 原生各格
        const nativeCases = [
            ['燈箱背板（content 與 pop 之外）', { inContent: false, moreBtn }],
            ['劇照舞台（.lbx-stills-stage）', { inStillsStage: true, moreBtn }],
            ['輸入框', { inEditable: true, moreBtn }],
            ['畫面上沒有 ⋯ 按鈕', { moreBtn: null }],
            ['Shift＋Ctrl＋點按', { moreBtn }, { shiftKey: true, ctrlKey: true, button: 0 }],
        ];
        for (const [label, opts, evOpts] of nativeCases) {
            const { comp, opened } = makeLbxComp();
            const ev = makeEvent({ target: makeLbxTarget(opts), ...evOpts });
            comp.wallMenuContextMenu(ev);
            assert.equal(ev.defaultPrevented, false, `${label} 應放行系統選單`);
            assert.equal(opened.length, 0, `${label} 不應呼叫 lbxPopOpen`);
        }

        // Shift + 右鍵
        const shift = makeLbxComp();
        const shiftEv = makeEvent({ target: makeLbxTarget({ moreBtn }), shiftKey: true, button: 2 });
        shift.comp.wallMenuContextMenu(shiftEv);
        assert.equal(shiftEv.defaultPrevented, false, 'Shift+右鍵應放行系統選單');
        assert.equal(shift.opened.length, 0);

        // 反白字上
        withGlobals({
            isCollapsed: false,
            toString: () => 'ABC',
            getRangeAt: () => ({ getClientRects: () => [{ left: 100, top: 100, right: 200, bottom: 160 }] }),
            removeAllRanges() {},
        }, () => {
            const sel = makeLbxComp();
            const target = makeLbxTarget({ moreBtn });
            sel.comp.wallMenuMouseDown(makeEvent({ target, clientX: 120, clientY: 140 }));
            const ev = makeEvent({ target, clientX: 120, clientY: 140 });
            sel.comp.wallMenuContextMenu(ev);
            assert.equal(ev.defaultPrevented, false, '反白字上右鍵應放行系統選單');
            assert.equal(sel.opened.length, 0);
        });

        // 觸控長按不攔、不出選單
        const touch = makeLbxComp();
        const touchEv = makeEvent({ target: makeLbxTarget({ moreBtn }), pointerType: 'touch' });
        touch.comp.wallMenuContextMenu(touchEv);
        assert.equal(touchEv.defaultPrevented, false, '觸控長按應放行');
        assert.equal(touch.opened.length, 0);

        // 裁切中：preventDefault 且不出選單
        const crop = makeLbxComp({ _maskVisible: true });
        const cropEv = makeEvent({ target: makeLbxTarget({ moreBtn }) });
        crop.comp.wallMenuContextMenu(cropEv);
        assert.equal(cropEv.defaultPrevented, true, '裁切中應 preventDefault');
        assert.equal(crop.opened.length, 0, '裁切中不應呼叫 lbxPopOpen');

        // 已在選單浮窗上右鍵：preventDefault 但不重開移位
        const onMenu = makeLbxComp({ lbxPop: { kind: 'menu' } });
        const onMenuEv = makeEvent({ target: makeLbxTarget({ inContent: false, inPop: true, moreBtn }) });
        onMenu.comp.wallMenuContextMenu(onMenuEv);
        assert.equal(onMenuEv.defaultPrevented, true, '選單浮窗上右鍵應 preventDefault');
        assert.equal(onMenu.opened.length, 0, '選單浮窗上右鍵不應呼叫 lbxPopOpen');
    });
});

test('test_lbx_contextmenu_ctrl_click_eats_one_click', () => {
    withGlobals(null, () => {
        const moreBtn = { getAttribute: (n) => (n === 'data-lbx-anchor' ? 'actressMenu' : null) };
        const target = makeLbxTarget({ moreBtn });
        const { comp, opened } = makeLbxComp();

        comp.wallMenuPointerDown(makeEvent({ target, button: 0, pointerType: 'mouse', ctrlKey: true }));
        const ctxEv = makeEvent({ target, button: 0, pointerType: 'mouse', ctrlKey: true });
        comp.wallMenuContextMenu(ctxEv);
        assert.equal(ctxEv.defaultPrevented, true, 'Ctrl+點按應攔截系統選單');
        assert.equal(opened.length, 1, 'Ctrl+點按應呼叫 lbxPopOpen');
        assert.equal(opened[0].kind, 'actressMenu');

        const firstClick = makeEvent({ target, button: 0 });
        comp.wallMenuClickCapture(firstClick);
        assert.equal(firstClick.defaultPrevented, true, '緊接 Ctrl+點按的第一下 click 應 preventDefault');
        assert.equal(firstClick.stopped, true, '緊接 Ctrl+點按的第一下 click 應 stopPropagation');

        const secondClick = makeEvent({ target, button: 0 });
        comp.wallMenuClickCapture(secondClick);
        assert.equal(secondClick.defaultPrevented, false, '第二次 click 應放行');
        assert.equal(secondClick.stopped, false, '第二次 click 不應被阻斷');
    });
});
