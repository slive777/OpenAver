// TASK-224b-T6b：notice 優先序、到期、pending 延遲、seek 讓位
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createNotice, NOTICE_MS } from '../vr/vr-notice.js';
import { LOADING_HUD_DELAY_MS } from '../vr/vr-hud.js';

test('T6b-U1 notice resolve table', () => {
    const delay = LOADING_HUD_DELAY_MS;
    const ms = 1500;

    // 失敗優先於 pending
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail();
        assert.equal(n.resolve({ now: 1000, pending: true }), 'unplayable');
        assert.equal(n.resolve({ now: 2000, pending: false }), 'unplayable');
    }

    // pending 無失敗 → 延遲後 loading；延遲內 null
    {
        const n2 = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n2.clear(1000);
        assert.equal(n2.resolve({ now: 1000 + delay - 1, pending: true }), null);
        assert.equal(n2.resolve({ now: 1000 + delay, pending: true }), 'loading');
        assert.equal(n2.resolve({ now: 1000 + delay + 50, pending: false }), null);
    }

    // restoring（pending）期間失敗字不倒數；回 idle 第一格起算 noticeMs；剛好到期才消失
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail();
        // pending 很久：字仍在、不倒數
        assert.equal(n.resolve({ now: 5000, pending: true }), 'unplayable');
        assert.equal(n.resolve({ now: 9000, pending: true }), 'unplayable');
        // 回 idle 第一格起算
        assert.equal(n.resolve({ now: 10000, pending: false }), 'unplayable');
        assert.equal(n.resolve({ now: 10000 + ms - 1, pending: false }), 'unplayable');
        assert.equal(n.resolve({ now: 10000 + ms, pending: false }), null);
    }

    // clear() 當格換成 loading（舊失敗立刻清掉；延遲後才 loading）
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail();
        assert.equal(n.resolve({ now: 50, pending: false }), 'unplayable');
        n.clear(200);
        assert.equal(n.resolve({ now: 200, pending: true }), null);
        assert.equal(n.resolve({ now: 200 + delay, pending: true }), 'loading');
    }

    // 點別張：舊失敗立刻清；最多空 300ms
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail();
        n.clear(3000);
        assert.equal(n.resolve({ now: 3000, pending: true }), null);
        assert.notEqual(n.resolve({ now: 3000, pending: true }), 'unplayable');
    }

    // seek 讓位：清掉失敗字
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail();
        assert.equal(n.resolve({ now: 100, pending: false }), 'unplayable');
        n.yieldSeek();
        assert.equal(n.resolve({ now: 110, pending: false }), null);
    }

    assert.equal(NOTICE_MS, 4000);
});

test('PICK-U4 pick_failed vs unplayable priority', () => {
    const delay = LOADING_HUD_DELAY_MS;
    const ms = 1500;

    // unplayable 生效中 fail('pick_failed') 無效
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail('unplayable');
        assert.equal(n.resolve({ now: 100, pending: false }), 'unplayable');
        n.fail('pick_failed');
        assert.equal(n.resolve({ now: 200, pending: false }), 'unplayable');
    }

    // pick_failed 生效中 fail('unplayable') 覆蓋並重新計時
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail('pick_failed');
        assert.equal(n.resolve({ now: 1000, pending: false }), 'pick_failed');
        n.fail('unplayable');
        assert.equal(n.resolve({ now: 1000, pending: false }), 'unplayable');
        assert.equal(n.resolve({ now: 1000 + ms - 1, pending: false }), 'unplayable');
        assert.equal(n.resolve({ now: 1000 + ms, pending: false }), null);
    }

    // pick_failed 到期；clear／yieldSeek 清除
    {
        const n = createNotice({ noticeMs: ms, loadingDelayMs: delay });
        n.fail('pick_failed');
        assert.equal(n.resolve({ now: 500, pending: false }), 'pick_failed');
        assert.equal(n.resolve({ now: 500 + ms, pending: false }), null);

        n.fail('pick_failed');
        assert.equal(n.resolve({ now: 2000, pending: false }), 'pick_failed');
        n.clear(2100);
        assert.equal(n.resolve({ now: 2100, pending: false }), null);

        n.fail('pick_failed');
        n.yieldSeek();
        assert.equal(n.resolve({ now: 3000, pending: false }), null);
    }
});
