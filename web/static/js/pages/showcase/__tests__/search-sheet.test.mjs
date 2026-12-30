import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';
import { stateSearchSheet } from '../state-search-sheet.js';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;
globalThis.window.scrollTo = () => {};

let uiStore = { toolbarOpen: true };
globalThis.Alpine = {
    store: () => uiStore,
};

const IMPORTMAP = {
    '@/settings/': 'pages/settings/',
    '@/shared/': 'shared/',
    '@/components/': 'components/',
    '@/search/': 'pages/search/',
    '@/showcase/': 'pages/showcase/',
    '@/scanner/': 'pages/scanner/',
};
const STATIC_JS_ROOT = pathToFileURL(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/',
).href;

const loaderCode = `
const IMPORTMAP = ${JSON.stringify(IMPORTMAP)};
const STATIC_JS_ROOT = ${JSON.stringify(STATIC_JS_ROOT)};
export async function resolve(specifier, context, nextResolve) {
    for (const [prefix, rel] of Object.entries(IMPORTMAP)) {
        if (specifier.startsWith(prefix)) {
            return nextResolve(STATIC_JS_ROOT + rel + specifier.slice(prefix.length), context);
        }
    }
    if (specifier.startsWith('@/')) {
        return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    }
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const { stateVideos } = await import('../state-videos.js');
const { stateActress } = await import('../state-actress.js');

function makeComponent(overrides) {
    return Object.assign({}, stateVideos(), stateActress(), stateSearchSheet(), overrides);
}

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

test('onSearchSheetEnter closes the sheet only for a non-composing mobile Enter', () => {
    uiStore = { toolbarOpen: true };
    const mobile = makeComponent({ _pillPopoverEnabled: false });

    mobile.onSearchSheetEnter({ isComposing: true, keyCode: 13 });
    assert.equal(uiStore.toolbarOpen, true);

    mobile.onSearchSheetEnter({ isComposing: false, keyCode: 229 });
    assert.equal(uiStore.toolbarOpen, true);

    mobile.onSearchSheetEnter({ isComposing: false, keyCode: 13 });
    assert.equal(uiStore.toolbarOpen, false);

    uiStore = { toolbarOpen: true };
    const desktop = makeComponent({ _pillPopoverEnabled: true });
    desktop.onSearchSheetEnter({ isComposing: false, keyCode: 13 });
    assert.equal(uiStore.toolbarOpen, true);
});

test('closing the search sheet applies pending text before recording it', () => {
    // 影片牆：舊片數 0、新字有結果 → 套 1 次、記到新字
    {
        let applyCalls = 0;
        const recorded = [];
        const c = makeComponent({
            _pillPopoverEnabled: false,
            showFavoriteActresses: false,
            search: 'new-hit',
            _appliedSearch: '',
            filteredCount: 0,
            onSearchChange() {
                applyCalls += 1;
                this._appliedSearch = this.search;
                this.filteredCount = 3;
            },
            recentRecord(w) { recorded.push(w); },
        });
        c.onSearchSheetClosed();
        assert.equal(applyCalls, 1);
        assert.deepEqual(recorded, ['new-hit']);
    }

    // 影片牆：舊片數 5、新字查無（新片數 0）→ 套 1 次、沒記
    {
        let applyCalls = 0;
        const recorded = [];
        const c = makeComponent({
            _pillPopoverEnabled: false,
            showFavoriteActresses: false,
            search: 'no-hit',
            _appliedSearch: 'old',
            filteredCount: 5,
            onSearchChange() {
                applyCalls += 1;
                this._appliedSearch = this.search;
                this.filteredCount = 0;
            },
            recentRecord(w) { recorded.push(w); },
        });
        c.onSearchSheetClosed();
        assert.equal(applyCalls, 1);
        assert.deepEqual(recorded, []);
    }

    // 女優牆：onActressSearchChange 被呼叫 1 次、沒記任何詞
    {
        let actressApplyCalls = 0;
        const recorded = [];
        const c = makeComponent({
            _pillPopoverEnabled: false,
            showFavoriteActresses: true,
            actressSearch: 'yua',
            _appliedActressSearch: '',
            onActressSearchChange() {
                actressApplyCalls += 1;
                this._appliedActressSearch = this.actressSearch;
            },
            recentRecord(w) { recorded.push(w); },
        });
        c.onSearchSheetClosed();
        assert.equal(actressApplyCalls, 1);
        assert.deepEqual(recorded, []);
    }

    // 桌機：都不呼叫
    {
        let applyCalls = 0;
        let actressApplyCalls = 0;
        const recorded = [];
        const c = makeComponent({
            _pillPopoverEnabled: true,
            showFavoriteActresses: false,
            search: 'desk',
            _appliedSearch: '',
            actressSearch: 'desk-a',
            _appliedActressSearch: '',
            filteredCount: 2,
            onSearchChange() { applyCalls += 1; },
            onActressSearchChange() { actressApplyCalls += 1; },
            recentRecord(w) { recorded.push(w); },
        });
        c.onSearchSheetClosed();
        c.showFavoriteActresses = true;
        c.onSearchSheetClosed();
        assert.equal(applyCalls, 0);
        assert.equal(actressApplyCalls, 0);
        assert.deepEqual(recorded, []);
    }
});

test('late or loading re-apply keeps the page while unsaved text still saves', () => {
    // 手機、字＝已套用＝已存 → 兩支都不呼叫 stub（影片牆另斷言 _reconcileHeroCard 0 次）
    {
        let animateCalls = 0;
        let heroCalls = 0;
        let actressAnimateCalls = 0;
        const c = makeComponent({
            _pillPopoverEnabled: false,
            search: 'abc',
            _appliedSearch: 'abc',
            actressSearch: 'xyz',
            _appliedActressSearch: 'xyz',
            _persistedShowcase: { search: 'abc', actressSearch: 'xyz' },
            _animateFilter() { animateCalls += 1; },
            _reconcileHeroCard() { heroCalls += 1; },
            _animateActressFilter() { actressAnimateCalls += 1; },
        });
        c.onSearchChange();
        c.onActressSearchChange();
        assert.equal(animateCalls, 0);
        assert.equal(heroCalls, 0);
        assert.equal(actressAnimateCalls, 0);
    }

    // 手機、字＝已套用但沒存過 → 照呼叫
    {
        let animateCalls = 0;
        let heroCalls = 0;
        let actressAnimateCalls = 0;
        const c = makeComponent({
            _pillPopoverEnabled: false,
            search: 'abc',
            _appliedSearch: 'abc',
            actressSearch: 'xyz',
            _appliedActressSearch: 'xyz',
            _persistedShowcase: { search: '', actressSearch: '' },
            _animateFilter() { animateCalls += 1; },
            _reconcileHeroCard() { heroCalls += 1; },
            _animateActressFilter() { actressAnimateCalls += 1; },
        });
        c.onSearchChange();
        c.onActressSearchChange();
        assert.equal(animateCalls, 1);
        assert.equal(heroCalls, 1);
        assert.equal(actressAnimateCalls, 1);
    }

    // 桌機、字＝已套用＝已存 → 照呼叫
    {
        let animateCalls = 0;
        let heroCalls = 0;
        let actressAnimateCalls = 0;
        const c = makeComponent({
            _pillPopoverEnabled: true,
            search: 'abc',
            _appliedSearch: 'abc',
            actressSearch: 'xyz',
            _appliedActressSearch: 'xyz',
            _persistedShowcase: { search: 'abc', actressSearch: 'xyz' },
            _animateFilter() { animateCalls += 1; },
            _reconcileHeroCard() { heroCalls += 1; },
            _animateActressFilter() { actressAnimateCalls += 1; },
        });
        c.onSearchChange();
        c.onActressSearchChange();
        assert.equal(animateCalls, 1);
        assert.equal(heroCalls, 1);
        assert.equal(actressAnimateCalls, 1);
    }

    // 載入中：_appliedSearch: null、框裡有字，onSearchSheetClosed() → _animateFilter 0 次；女優牆同
    {
        let animateCalls = 0;
        let actressAnimateCalls = 0;
        const c = makeComponent({
            _pillPopoverEnabled: false,
            showFavoriteActresses: false,
            search: 'restored',
            _appliedSearch: null,
            actressSearch: 'restored-a',
            _appliedActressSearch: null,
            _persistedShowcase: { search: 'restored', actressSearch: 'restored-a' },
            _animateFilter() { animateCalls += 1; },
            _reconcileHeroCard() {},
            _animateActressFilter() { actressAnimateCalls += 1; },
        });
        c.onSearchSheetClosed();
        c.showFavoriteActresses = true;
        c.onSearchSheetClosed();
        assert.equal(animateCalls, 0);
        assert.equal(actressAnimateCalls, 0);
    }
});

function makeKeywordContext(overrides) {
    uiStore = { toolbarOpen: false };
    const input = makeInput('');
    const ctx = makeComponent(Object.assign({
        _pillPopoverEnabled: false,
        showFavoriteActresses: false,
        search: '',
        _appliedSearch: '',
        pills: [],
        filteredCount: 2,
        page: 2,
        $refs: { videoSearchInput: input },
        $nextTick: (fn) => fn(),
        saveState() { this._persistedShowcase = { search: this.search }; },
        recentRecord() {},
    }, overrides));
    return { ctx, input };
}

test('editing a keyword condition keeps the other typed word as a keyword', () => {
    // 框裡另有字：那串變成 keyword，點到的字進框裡，其他條件不動
    const { ctx, input } = makeKeywordContext({
        search: 'bbb',
        _appliedSearch: 'bbb',
        pills: [{ dim: 'keyword', value: 'aaa' }, { dim: 'tag', value: 'ttt' }],
    });
    ctx.editKeywordCondition('aaa');
    assert.equal(ctx.search, 'aaa');
    assert.deepEqual(ctx.pills, [{ dim: 'tag', value: 'ttt' }, { dim: 'keyword', value: 'bbb' }]);
    assert.equal(uiStore.toolbarOpen, true);
    assert.equal(input.calls.select, 1);

    // 框裡的字和另一枚 keyword 同字：不重複
    const dup = makeKeywordContext({
        search: 'BBB',
        _appliedSearch: 'BBB',
        pills: [{ dim: 'keyword', value: 'aaa' }, { dim: 'keyword', value: 'bbb' }],
    }).ctx;
    dup.editKeywordCondition('aaa');
    assert.deepEqual(dup.pills, [{ dim: 'keyword', value: 'bbb' }]);
});

test('moving a keyword into the box leaves the wall alone and closing does not reapply', () => {
    let animateCalls = 0;
    const { ctx } = makeKeywordContext({
        pills: [{ dim: 'keyword', value: 'aaa' }],
        _animateFilter() { animateCalls += 1; },
        _reconcileHeroCard() {},
    });
    ctx.editKeywordCondition('aaa');
    ctx.onSearchSheetClosed();
    assert.equal(animateCalls, 0);
    assert.equal(ctx.page, 2);
    assert.equal(ctx._persistedShowcase.search, 'aaa');
    assert.deepEqual(ctx.pills, []);
});

test('toggleOrder applies pending search text once before sorting', () => {
    const order = [];
    const c = makeComponent({
        _pillPopoverEnabled: false,
        showFavoriteActresses: false,
        mode: 'table',
        sort: 'date',
        order: 'asc',
        page: 1,
        search: 'new',
        _appliedSearch: '',
        onSearchChange() {
            order.push('apply');
            this._appliedSearch = this.search;
        },
        applyFilterAndSort() { order.push('sort'); },
        updatePagination() {},
        saveState() {},
    });
    c.toggleOrder();
    assert.deepEqual(order, ['apply', 'sort']);

    order.length = 0;
    c.toggleOrder();
    assert.deepEqual(order, ['sort']);

    // 桌機：有待套用文字也不在排序前先套
    order.length = 0;
    const d = makeComponent({
        _pillPopoverEnabled: true,
        showFavoriteActresses: false,
        mode: 'table',
        sort: 'date',
        order: 'asc',
        page: 1,
        search: 'desk',
        _appliedSearch: '',
        onSearchChange() {
            order.push('apply');
            this._appliedSearch = this.search;
        },
        applyFilterAndSort() { order.push('sort'); },
        updatePagination() {},
        saveState() {},
    });
    d.toggleOrder();
    assert.deepEqual(order, ['sort']);
});
