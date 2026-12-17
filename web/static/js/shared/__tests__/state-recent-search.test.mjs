/**
 * state-recent-search.js 分片測試（TASK-221b-T1）
 */
import { test, mock } from 'node:test';
import assert from 'node:assert/strict';
import { mergeState } from '../merge-state.js';
import { readList, typingStep } from '../recent-search.js';

globalThis.window = globalThis;

const { recentSearchState } = await import('../state-recent-search.js');

function memStorage(initial = {}) {
    const store = { ...initial };
    return {
        store,
        getItem(k) {
            return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
        },
        setItem(k, v) {
            store[k] = String(v);
        },
        removeItem(k) {
            delete store[k];
        },
    };
}

function makeHarness({
    text = '',
    found = 1,
    blocked = false,
    storage = memStorage(),
    withFoundCount = true,
} = {}) {
    let currentText = text;
    let currentFound = found;
    const picks = [];
    // 四個注入函式一律以頁面元件（this）為第一參數
    const deps = {
        getText: (ctx) => {
            assert.ok(ctx, 'getText 必須收到 this');
            return currentText;
        },
        pick: (ctx, word) => {
            assert.ok(ctx, 'pick 必須收到 this');
            picks.push(word);
        },
        isBlocked: (ctx) => {
            assert.ok(ctx, 'isBlocked 必須收到 this');
            return blocked;
        },
        storage,
    };
    if (withFoundCount) {
        deps.foundCount = (ctx) => {
            assert.ok(ctx, 'foundCount 必須收到 this');
            return currentFound;
        };
    }
    const s = mergeState(recentSearchState(deps));
    return {
        s,
        storage,
        picks,
        setText(v) {
            currentText = v;
        },
        setFound(n) {
            currentFound = n;
        },
        setBlocked(b) {
            blocked = b;
        },
        type(v) {
            currentText = v;
            s.recentInput['@input'].call(s, { isComposing: false });
        },
        composeInput(v) {
            currentText = v;
            s.recentInput['@input'].call(s, { isComposing: true });
        },
        compositionStart() {
            s.recentInput['@compositionstart'].call(s);
        },
        compositionEnd(v) {
            currentText = v;
            s.recentInput['@compositionend'].call(s, { target: { value: v } });
        },
        leave(relatedTarget = null) {
            s.recentInput['@focusout'].call(s, { relatedTarget });
        },
        focus() {
            s.recentInput['@focus'].call(s);
        },
        pointerdown() {
            s.recentInput['@pointerdown'].call(s);
        },
        esc() {
            s.recentInput['@keydown.escape'].call(s);
        },
    };
}

test('[221b-T1-1] 打字狀態機：半截／漏記／多記／I4／組字', () => {
    mock.timers.enable({ apis: ['setTimeout'] });
    try {
        // ── 純 typingStep 規則表（字面）──────────────────────────
        // 123 停找到 → 清空 → 456 停 → 清空
        let cand = null;
        let r = typingStep(cand, { type: 'input', v: '123' });
        cand = r.cand;
        r = typingStep(cand, { type: 'settle', now: '123', settleText: '123', found: true });
        cand = r.cand;
        assert.equal(cand, '123');
        r = typingStep(cand, { type: 'input', v: '' });
        assert.equal(r.submit, '123');
        cand = r.cand;
        r = typingStep(cand, { type: 'input', v: '456' });
        cand = r.cand;
        r = typingStep(cand, { type: 'settle', now: '456', settleText: '456', found: true });
        cand = r.cand;
        r = typingStep(cand, { type: 'input', v: '' });
        assert.equal(r.submit, '456');

        // 換詞：ccd-123 → 9，立刻提交
        cand = 'ccd-123';
        r = typingStep(cand, { type: 'input', v: '9' });
        assert.equal(r.submit, 'ccd-123');
        assert.equal(r.cand, null);

        // 嚴格延長：cand=ccd-12 → v=ccd-123 ⇒ cand=null、不提交
        cand = 'ccd-12';
        r = typingStep(cand, { type: 'input', v: 'ccd-123' });
        assert.equal(r.submit, null);
        assert.equal(r.cand, null);

        // 退格縮短：cand 不動
        cand = 'ccd-123';
        r = typingStep(cand, { type: 'input', v: 'ccd-12' });
        assert.equal(r.cand, 'ccd-123');
        assert.equal(r.submit, null);

        // settle 退格中：cand 比 now 長且以 now 為前綴 → 不動
        r = typingStep('ccd-123', {
            type: 'settle',
            now: 'ccd-1',
            settleText: 'ccd-1',
            found: true,
        });
        assert.equal(r.cand, 'ccd-123');

        // I4：now 空或 ≠ settleText → 不動
        r = typingStep(null, { type: 'settle', now: '', settleText: 'xyz', found: true });
        assert.equal(r.cand, null);
        assert.equal(r.submit, null);
        r = typingStep(null, { type: 'settle', now: 'other', settleText: 'xyz', found: true });
        assert.equal(r.cand, null);

        // 找不到 → cand=null
        r = typingStep('x', { type: 'settle', now: 'x', settleText: 'x', found: false });
        assert.equal(r.cand, null);

        // 剛好是前綴（全選打 c）→ 不提交
        cand = 'ccd-123';
        r = typingStep(cand, { type: 'input', v: 'c' });
        assert.equal(r.submit, null);
        assert.equal(r.cand, 'ccd-123');
        // 再打成 cx → 立刻提交
        r = typingStep(cand, { type: 'input', v: 'cx' });
        assert.equal(r.submit, 'ccd-123');
        assert.equal(r.cand, null);

        // ── 分片＋mock timers 整合 ───────────────────────────────
        const h = makeHarness();

        // 123 停1s找到→清空→456 停→清空 ⇒ [456,123]
        h.type('123');
        mock.timers.tick(1000);
        h.type('');
        h.type('456');
        mock.timers.tick(1000);
        h.type('');
        assert.deepEqual(readList(h.storage), ['456', '123']);

        // 逐字慢打 ccd-123 只剩完整詞
        const h2 = makeHarness();
        const chars = ['c', 'cc', 'ccd', 'ccd-', 'ccd-1', 'ccd-12', 'ccd-123'];
        for (const c of chars) {
            h2.type(c);
            mock.timers.tick(1001);
        }
        h2.leave();
        assert.deepEqual(readList(h2.storage), ['ccd-123']);

        // ccd-12 停滿→打 3→<1s 離開 ⇒ 空（規則③）
        const h3 = makeHarness();
        h3.type('ccd-12');
        mock.timers.tick(1000); // cand=ccd-12
        h3.type('ccd-123'); // 嚴格延長 ⇒ cand=null
        mock.timers.tick(500); // <1s
        h3.leave();
        assert.deepEqual(readList(h3.storage), []);

        // 對照：延長後停滿 1s 找到再離開 ⇒ 記 ccd-123
        const h3b = makeHarness();
        h3b.type('ccd-12');
        mock.timers.tick(1000);
        h3b.type('ccd-123');
        mock.timers.tick(1000);
        h3b.leave();
        assert.deepEqual(readList(h3b.storage), ['ccd-123']);

        // 換詞立刻提交（在 9 停滿之前就讀儲存）
        const h4 = makeHarness();
        h4.type('ccd-123');
        mock.timers.tick(1000);
        h4.type('9'); // 立刻提交 ccd-123
        assert.deepEqual(readList(h4.storage), ['ccd-123']); // 在 9 停滿前
        mock.timers.tick(1000);
        h4.leave();
        assert.deepEqual(readList(h4.storage), ['9', 'ccd-123']);

        // 換詞後 9 找不到 ⇒ 只有 ccd-123
        const h4b = makeHarness();
        h4b.type('ccd-123');
        mock.timers.tick(1000);
        h4b.setFound(0);
        h4b.type('9');
        mock.timers.tick(1000);
        h4b.leave();
        assert.deepEqual(readList(h4b.storage), ['ccd-123']);

        // 退格刪光 ⇒ 記 ccd-123（不是 ccd-1）
        const h5 = makeHarness();
        h5.type('ccd-123');
        mock.timers.tick(1001);
        h5.type('ccd-12');
        mock.timers.tick(1001);
        h5.type('ccd-1');
        mock.timers.tick(1001);
        h5.type('');
        assert.deepEqual(readList(h5.storage), ['ccd-123']);

        // <1s 離開 ⇒ 空；邊界 999 vs 1000
        const h6 = makeHarness();
        h6.type('1');
        mock.timers.tick(999);
        h6.leave();
        assert.deepEqual(readList(h6.storage), []);
        const h6b = makeHarness();
        h6b.type('1');
        mock.timers.tick(1000);
        h6b.leave();
        assert.deepEqual(readList(h6b.storage), ['1']);

        // 找不到片停住→清空 ⇒ 空
        const h7 = makeHarness({ found: 0 });
        h7.type('nope');
        mock.timers.tick(1000);
        h7.type('');
        assert.deepEqual(readList(h7.storage), []);

        // 123 找到 → 延長成 1234 找不到 → 清空 ⇒ 空
        const h8 = makeHarness();
        h8.type('123');
        mock.timers.tick(1000);
        h8.setFound(0);
        h8.type('1234');
        mock.timers.tick(1000);
        h8.type('');
        assert.deepEqual(readList(h8.storage), []);

        // I4：程式清空框（只改 getText，不觸發 input），foundCount 回正數 ⇒ 不記
        const h9 = makeHarness({ found: 99 });
        h9.type('xyz');
        h9.setText(''); // 程式清空，無 input 事件
        mock.timers.tick(1000);
        assert.deepEqual(readList(h9.storage), []);
        h9.leave();
        assert.deepEqual(readList(h9.storage), []);

        // 組字：與一般打字同樣計時；暫定 cand 在組字換詞時不提交
        // ① 組字中 FC2-49 停 → 清空 ⇒ 記
        const c1 = makeHarness();
        c1.compositionStart();
        c1.composeInput('FC2-49');
        mock.timers.tick(1000);
        c1.composeInput('');
        assert.deepEqual(readList(c1.storage), ['FC2-49']);

        // ② 巨 停 → 選成 具（組字換詞）⇒ 不記巨；確認後停→離開 ⇒ [具]
        const c2 = makeHarness();
        c2.compositionStart();
        c2.composeInput('巨');
        mock.timers.tick(1000);
        c2.composeInput('具');
        assert.deepEqual(readList(c2.storage), []);
        c2.compositionEnd('具');
        mock.timers.tick(1000);
        c2.leave();
        assert.deepEqual(readList(c2.storage), ['具']);

        // ③ 巨停 → 巨ㄖㄨˇ（0 片）停 → 巨乳停 → 清空 ⇒ [巨乳]
        const c3 = makeHarness();
        c3.compositionStart();
        c3.composeInput('巨');
        mock.timers.tick(1000);
        c3.setFound(0);
        c3.composeInput('巨ㄖㄨˇ');
        mock.timers.tick(1000);
        c3.setFound(1);
        c3.composeInput('巨乳');
        mock.timers.tick(1000);
        c3.composeInput('');
        assert.deepEqual(readList(c3.storage), ['巨乳']);

        // ④ 非組字 abc 停 → compositionStart → 組字換詞 ⇒ 仍記 abc（非暫定）
        const c4 = makeHarness();
        c4.type('abc');
        mock.timers.tick(1000);
        c4.compositionStart();
        c4.composeInput('ㄐ');
        assert.deepEqual(readList(c4.storage), ['abc']);

        // 搜尋頁（無 foundCount）打字不記
        const h11 = makeHarness({ withFoundCount: false });
        h11.type('abc');
        mock.timers.tick(1000);
        h11.leave();
        assert.deepEqual(readList(h11.storage), []);
        // 但 recentRecord 仍可記
        h11.s.recentRecord('abc');
        assert.deepEqual(readList(h11.storage), ['abc']);
    } finally {
        mock.timers.reset();
    }
});

test('[221b-T1-3] 儲存壞掉不得擋搜尋', () => {
    const cases = [
        {
            name: 'getItem 丟例外',
            storage: {
                getItem() {
                    throw new Error('get boom');
                },
                setItem() {},
            },
        },
        {
            name: 'setItem 丟例外',
            storage: {
                getItem() {
                    return null;
                },
                setItem() {
                    throw new Error('set boom');
                },
            },
        },
        {
            name: 'getItem 回 {bad',
            storage: memStorage({ openaver_recent_searches: '{bad' }),
        },
        {
            name: '合法 JSON 但非字串陣列',
            storage: memStorage({ openaver_recent_searches: JSON.stringify([1, 'a']) }),
        },
    ];

    for (const c of cases) {
        const picks = [];
        const s = mergeState(
            recentSearchState({
                getText: (ctx) => {
                    assert.ok(ctx);
                    return '';
                },
                pick: (ctx, word) => {
                    assert.ok(ctx);
                    picks.push(word);
                },
                isBlocked: () => false,
                foundCount: () => 1,
                storage: c.storage,
            }),
        );
        assert.doesNotThrow(() => s.recentRecord('hello'));
        picks.length = 0;
        assert.doesNotThrow(() => s.recentPick('hello'));
        assert.deepEqual(picks, ['hello'], c.name);
    }
});

test('[221b-T1-4] 開關狀態轉移', () => {
    const storage = memStorage({
        openaver_recent_searches: JSON.stringify(['alpha', 'beta']),
    });
    let text = '';
    let blocked = false;
    const s = mergeState(
        recentSearchState({
            getText: (ctx) => {
                assert.ok(ctx);
                return text;
            },
            pick: (ctx) => {
                assert.ok(ctx);
            },
            isBlocked: (ctx) => {
                assert.ok(ctx);
                return blocked;
            },
            foundCount: () => 1,
            storage,
        }),
    );

    // recentInput 鍵集合：含必要鍵、不含 scroll／resize
    const keys = Object.keys(s.recentInput);
    for (const k of ['@focus', '@input', '@keydown.escape']) {
        assert.ok(keys.includes(k), `missing ${k}`);
    }
    assert.equal(keys.includes('@scroll'), false);
    assert.equal(keys.includes('@resize'), false);
    assert.equal(keys.some((k) => k.includes('scroll')), false);
    assert.equal(keys.some((k) => k.includes('resize')), false);

    // 空框＋有項目＋未被擋 → 開後 recentShown 真
    s.recentInput['@focus'].call(s);
    assert.equal(s.recentOpen, true);
    assert.deepEqual(s.recentItems, ['alpha', 'beta']);
    assert.equal(s.recentShown(), true);

    // 打一字 → 假
    text = 'x';
    s.recentInput['@input'].call(s, { isComposing: false });
    assert.equal(s.recentShown(), false);

    // 刪光 → 真（input 後框變空再開）
    text = '';
    s.recentInput['@input'].call(s, { isComposing: false });
    assert.equal(s.recentShown(), true);

    // 框上 Esc → 關
    s.recentInput['@keydown.escape'].call(s);
    assert.equal(s.recentOpen, false);
    assert.equal(s.recentShown(), false);

    // pointerdown 再開（已在框內被 Esc 收掉後再點一次）
    s.recentInput['@pointerdown'].call(s);
    assert.equal(s.recentShown(), true);

    // 清單內 Esc → 關
    s.recentClose();
    assert.equal(s.recentOpen, false);

    // 重開後外點 → 關
    s.recentInput['@focus'].call(s);
    assert.equal(s.recentShown(), true);
    s.recentOutsidePointerdown({
        target: { closest: () => null },
    });
    assert.equal(s.recentOpen, false);

    // 重開後 wheel → 關
    s.recentInput['@focus'].call(s);
    s.recentWheel();
    assert.equal(s.recentOpen, false);

    // isBlocked 真 → 假
    s.recentInput['@focus'].call(s);
    blocked = true;
    assert.equal(s.recentShown(), false);
    blocked = false;
    assert.equal(s.recentShown(), true);

    // focusout 去清單內 → 不關
    s.recentInput['@focusout'].call(s, {
        relatedTarget: { closest: (sel) => (sel === '[data-recent-list]' ? {} : null) },
    });
    assert.equal(s.recentOpen, true);

    // focusout 去外面 → 關
    s.recentInput['@focusout'].call(s, { relatedTarget: null });
    assert.equal(s.recentOpen, false);

    // 點選項 → 關
    s.recentInput['@focus'].call(s);
    s.recentPick('alpha');
    assert.equal(s.recentOpen, false);

    // 清除 → 清單空、收起、不再出現
    storage.setItem('openaver_recent_searches', JSON.stringify(['z']));
    s.recentInput['@focus'].call(s);
    assert.equal(s.recentShown(), true);
    s.recentClear();
    assert.deepEqual(readList(storage), []);
    assert.deepEqual(s.recentItems, []);
    assert.equal(s.recentOpen, false);
    assert.equal(s.recentShown(), false);

    // Alpine 的 x-bind 先於 x-model 執行：事件的框值才是這次輸入。
    mock.timers.enable({ apis: ['setTimeout'] });
    try {
        const h = makeHarness({ storage: memStorage({ openaver_recent_searches: '["alpha"]' }) });
        h.focus();
        h.s.recentInput['@input'].call(h.s, { target: { value: 'new' } });
        assert.equal(h.s.recentOpen, false);
        h.setText('new');
        mock.timers.tick(1000);
        h.s.recentInput['@input'].call(h.s, { target: { value: '' } });
        assert.equal(h.s.recentOpen, true);
        assert.deepEqual(readList(h.storage), ['new', 'alpha']);
        h.setText('');
        assert.equal(h.s.recentShown(), true);

        h.compositionStart();
        h.s.recentInput['@compositionend'].call(h.s, { target: { value: '組字' } });
        h.setText('組字');
        mock.timers.tick(1000);
        h.leave();
        assert.deepEqual(readList(h.storage), ['組字', 'new', 'alpha']);
    } finally {
        mock.timers.reset();
    }
});
