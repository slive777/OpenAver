// 235d-T2：整理結果要說實話。單片併成一則、批次併進總結，而且不被連動提示蓋掉。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../../shared/__tests__/page-harness.mjs';

const settle = () => new Promise((r) => setTimeout(r));
const file = (number) => ({ path: `/下載/${number}.mp4`, filename: `${number}.mp4`, number, searched: true, searchResults: [{ number, title: number, actors: [], tags: [], cover: '' }], selectedCandidateIndex: 0, has_nfo: false, skipReason: '', user_tags: [] });
const rowEl = { querySelector: () => null, querySelectorAll: () => [], getBoundingClientRect: () => ({ width: 0, height: 0 }) };

// rows＝有沒有檔案列；later＝$nextTick 延後執行（真的 Alpine 是這樣）
async function organizePage(replies, { rows = true, later = false } = {}) {
    let i = 0;
    const page = await openPage('search', (m, p) => p === '/api/scrape-single' ? { success: true, db_sync_status: 'synced', cover_path: '/c', ...replies[i++] } : undefined);
    await import('../../file.js');
    document.querySelectorAll = () => rows ? replies.map(() => rowEl) : [];
    if (later) page.state.$nextTick = (fn) => queueMicrotask(fn);
    page.state.listMode = 'file';
    page.state.fileList = replies.map((_, n) => file(`A-${n + 1}`));
    return page;
}

test('單片整理：沿用／資料檔／標籤／沒封面併成一則，連動提示蓋不掉', async () => {
    const cells = [
        [{ reused_existing: true }, 'info', ['organize_reused']],
        [{ nfo_failed: true }, 'warning', ['organize_nfo_failed']],
        [{ nfo_failed: true, tags_not_saved: true }, 'warning', ['organize_tags_not_saved']],
        [{ cover_path: null }, 'warning', ['organize_no_cover']],
        [{ nfo_failed: true, db_sync_status: 'not_linked' }, 'warning', ['organize_nfo_failed', 'db_not_synced']],
        [{ reused_existing: true, used_fallbacks: ['女優'] }, 'warning', ['organize_reused', 'fields_defaulted']],
    ];
    for (const rows of [true, false]) {
        for (const [reply, type, keys] of cells) {
            const page = await organizePage([reply], { rows });
            await page.state.scrapeSingle(0);
            await settle();
            const last = page.toasts.at(-1);
            assert.deepEqual([...last.msg.matchAll(/search\.toast\.(\w+)/g)].map((x) => x[1]), keys, JSON.stringify(reply));
            assert.equal(last.type, type, JSON.stringify(reply));
        }
    }
    // 空白卡本來就沒封面 → 不說
    const page = await organizePage([{ cover_path: null }]);
    page.state.fileList = [{ ...file('A-1'), searchResults: [], blankCard: { number: 'A-1', title: '手填' } }];
    await page.state.scrapeSingle(0);
    await settle();
    assert.deepEqual(page.toasts, []);
});

test('批次整理：併在總結一則，排在最後一部的連動提示後面', async () => {
    const page = await organizePage([{ reused_existing: true }, { nfo_failed: true }, { nfo_failed: true, tags_not_saved: true }, { cover_path: null, db_sync_status: 'not_linked' }], { later: true });
    await page.state.scrapeAll();
    await settle();
    const last = page.toasts.at(-1);
    for (const key of ['reused', 'tags_not_saved', 'nfo_failed', 'no_cover']) {
        assert.ok(last.msg.includes(`organize_${key}_suffix {"count":1}`), `${key}: ${last.msg}`);
    }
    assert.equal(last.type, 'warning');
    assert.equal(page.toasts.filter((t) => t.msg.includes('search.toast.organize_')).length, 1);
});
