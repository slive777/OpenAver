// 片庫管理頁：資料夾清單、唯讀、更新片庫、一鍵補完——從使用者按下去，到送出什麼、清單剩什麼、提示說什麼。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';
import { press } from '../../../shared/__tests__/page-buttons.mjs';

const dir = (path, readonly = false) => ({ path, readonly, output_path: '' });
const config = (directories) => ({ gallery: { directories }, scraper: { external_manager: 'off' } });
const paths = (s) => s.directories.map((d) => d.path);
const settle = () => new Promise((r) => setTimeout(r));
const sse = (...events) => ({ stream: new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join('')).body });

async function openScanner(routes, directories = [dir('/a'), dir('/b')]) {
    localStorage.clear();
    const page = await openPage('scanner', (method, path, body) => {
        const hit = routes[`${method} ${path}`];
        if (hit) return hit(body);
        if (path === '/api/config') return method === 'PUT' ? { success: true } : { success: true, data: config(directories) };
    });
    await page.state.loadConfig();
    return page;
}

test('忘記資料夾、開關唯讀：先問過才送、只動點的那一個；伺服器不肯就什麼都不變', async () => {
    let reply = { success: false, reason: 'generate_in_progress' };
    const page = await openScanner({ 'POST /api/gallery/forget-source': () => reply });
    const s = page.state;
    const asked = () => page.sent('POST', '/api/gallery/forget-source').map(({ body }) => [body.action, body.path]);
    for (const p of ['/還沒存', '/a']) {
        s.manualPath = p;
        s.addManualPath();
    }
    assert.deepEqual(paths(s), ['/a', '/b', '/還沒存'], '已經有的資料夾不能再加一次');
    assert.equal(page.toasts.at(-1).type, 'warning');

    await press(page, 'scanner', 'scanner.folder.remove_title', { dir: s.directories[1], idx: 1 });
    await settle();
    assert.equal(s.forgetConfirmModalOpen, true);
    assert.deepEqual(asked(), [], '還沒按確定就送出去了');
    await press(page, 'scanner', 'scanner.forget_confirm_modal.confirm');
    await settle();
    assert.deepEqual(asked(), [['remove', '/b']]);
    assert.deepEqual(paths(s), ['/a', '/b', '/還沒存'], '伺服器拒絕了，清單不能變');
    assert.equal(page.toasts.at(-1).type, 'error');

    reply = { success: true, forgotten: true, deleted_cards: 3, directories: [dir('/a')] };
    await s.forgetConfirmAccept();
    assert.deepEqual(paths(s), ['/a', '/還沒存'], '只能少掉那一個；還沒存的要留著');
    assert.equal(s.isFolderDirty, true);

    reply = { success: true, forgotten: true, directories: [dir('/a', true)] };
    s.onReadonlyToggleClick(0);
    await settle();
    await s.forgetConfirmAccept();
    s.onReadonlyToggleClick(0);
    await settle();
    await s.forgetConfirmAccept();
    assert.deepEqual(asked().slice(2), [['readonly_on', '/a'], ['readonly_off', '/a']], '唯讀的方向送反了');
});

test('更新片庫：新資料夾先存起來才開始；有片沒處理到要警告、重查待補；斷線要能再按', async () => {
    let put = { success: false, error: '磁碟滿了' };
    const page = await openScanner({ 'PUT /api/config': () => put, 'GET /api/gallery/missing-check': () => ({ success: true, data: { total_missing: 1, missing_nfo: 1, items: [{ file_path: '/a/1.mp4', number: 'A-1' }] } }) });
    const s = page.state;
    s.manualPath = '/new';
    s.addManualPath();

    await s.generate();
    assert.equal(page.streams.length, 0, '資料夾沒存成功就開始掃，會掃到舊清單');
    s.pendingNavigationUrl = 'http://x/showcase';
    s.dirtyCheckModalOpen = true;
    await press(page, 'scanner', 'scanner.dirty_modal.save');
    await settle();
    assert.equal(s.dirtyCheckModalOpen && location.href === 'http://x/', true, '沒存成功就離開，剛加的資料夾不見了');
    put = { success: true };
    await s.generate();
    assert.deepEqual(page.sent('PUT', '/api/config').at(-1).body.gallery.directories.map((d) => d.path), ['/a', '/b', '/new'], '新資料夾沒存進去');
    assert.equal(s.isFolderDirty, false);
    assert.equal(s.shouldWarnBeforeLeave().shouldWarn, true, '更新到一半離開要先問');

    const done = (stats) => page.streams.at(-1).onmessage({ data: JSON.stringify({ type: 'done', video_count: 9, output_path: '/o', readonly_stats: stats }) });
    done({ pruned: 4 });
    assert.equal(page.toasts.at(-1).type, 'success');
    await settle();
    assert.equal(s.missingItems.length, 1, '更新完沒有重新檢查待補清單');

    for (const [stat, words] of Object.entries({ source_errors: 'readonly_failed_count', failed: 'toast.failed_count', unreachable: 'unreachable_count', partial: 'partial_count', no_output: 'no_output_count' })) {
        await s.generate();
        done({ [stat]: 2 });
        assert.equal(page.toasts.at(-1).type, 'warning', `${stat}：有沒做到的，不能說「完成」`);
        assert.ok(page.toasts.at(-1).msg.includes(words), `${stat} 沒寫進提示`);
    }

    await s.generate();
    page.streams.at(-1).onerror();
    assert.equal(s.isBusy, false, '斷線後按鈕卡住，只能重新整理');
    assert.equal(s.state, 'error');
});

test('更新片庫：一般資料夾沒做到的要警告', async () => {
    const page = await openScanner({});
    const s = page.state;
    const run = async (extra) => {
        await s.generate();
        const before = page.toasts.length;
        page.streams.at(-1).onmessage({ data: JSON.stringify({ type: 'done', video_count: 3, output_path: '/o', readonly_stats: {}, ...extra }) });
        assert.equal(page.toasts.length, before + 1, '提示只有一格，第二則會蓋掉第一則');
        return page.toasts.at(-1);
    };
    // 跟後端端點測試同一份形狀
    const sample = { unreachable: 1, unreachable_names: ['D:/片庫'], failed: 1, bad_names: 1, bad_name_folders: ['D:/下載'] };
    const none = { unreachable: 0, unreachable_names: [], failed: 0, bad_names: 0, bad_name_folders: [] };
    for (const [extra, words] of [
        [{ general_stats: sample }, ['done_with_warnings', 'failed_count', 'folders_unreachable', 'D:/片庫', 'bad_names', 'D:/下載']],
        [{ general_stats: { ...none, unreachable: 1, unreachable_names: ['甲', '乙'] } }, ['folders_unreachable', '甲、乙']],
        [{ general_stats: { ...none, failed: 2 } }, ['failed_count']],
        [{ general_stats: { ...none, bad_names: 1, bad_name_folders: ['丙'] } }, ['bad_names', '丙']],
        [{ general_stats: sample, long_paths: ['x'] }, ['folders_unreachable', 'long_paths_warning']],
    ]) {
        const toast = await run(extra);
        assert.equal(toast.type, 'warning', JSON.stringify(extra));
        for (const word of words) assert.ok(toast.msg.includes(word), `提示少了 ${word}：${toast.msg}`);
        assert.equal(localStorage.getItem('avlist_last_status'), toast.msg, '重新整理後不能變回「完成」');
        assert.equal(s.progressStatus, toast.msg, '畫面上的狀態列不能還寫「完成」');
    }
    for (const extra of [{ general_stats: none }, {}]) {
        assert.equal((await run(extra)).type, 'success');
        assert.equal(localStorage.getItem('avlist_last_status'), 'scanner.stats.status_done');
        assert.equal(s.progressStatus, window.t('scanner.stats.status_done_count', { count: 3 }));
    }
});

test('一鍵補完：只補缺的、每部都送到；成功數照真的有補到算；中途斷線，剩下的下次接著補', async () => {
    const items = Array.from({ length: 45 }, (_, i) => ({ file_path: `/a/${i}.mp4`, number: `N-${i}` }));
    let round = 0;
    const leaveAsks = [];
    const page = await openScanner({
        'POST /api/batch-enrich': ({ items: batch }) => {
            round += 1;
            leaveAsks.push(page.state.shouldWarnBeforeLeave().shouldWarn);
            const done = batch.map((it, i) => ({ type: 'result-item', number: it.number, file_path: it.file_path, success: true, nfo_written: i === 0 }));
            return round === 2 ? sse(done[0]) : sse(...done, { type: 'done' });   // 第二批做到一半斷線
        },
    });
    const s = page.state;
    s.missingItems = items;
    await s.runMissingEnrich();
    assert.deepEqual(leaveAsks, [true, true], '補到一半離開要先問');
    assert.equal(s.isBusy, false);
    const pending = JSON.parse(localStorage.getItem('avlist_enrich_pending') || '[]');
    assert.deepEqual(pending.map((it) => it.number), items.slice(20).map((it) => it.number), '斷線後沒記住還剩哪些');

    s.missingItems = pending;
    s.resumeMissingEnrich();
    while (s.state === 'enriching') await settle();
    const sent = page.sent('POST', '/api/batch-enrich').map((c) => c.body);
    assert.deepEqual(sent.slice(2).flatMap((b) => b.items.map((it) => it.number)), pending.map((it) => it.number));
    assert.ok(sent.every((b) => b.mode === 'fill_missing'), '補完不可以重寫已經有的資料');
    assert.match(page.toasts.at(-1).msg, /"success":2,"failed":23/);
    assert.equal(page.toasts.at(-1).type, 'warning');
    assert.equal(localStorage.getItem('avlist_enrich_pending'), null);
});

test('補齊圖片有片沒補成：照實警告，不說補齊完成', async () => {
    const page = await openScanner({});
    const s = page.state;
    s.jellyfinImageCount = 1;
    s.runJellyfinImageUpdate();
    page.streams.at(-1).onmessage({ data: JSON.stringify({ type: 'done', updated: 1, failed: 2, too_long: 1 }) });
    assert.equal(page.toasts.at(-1).type, 'warning');
    assert.match(page.toasts.at(-1).msg, /jellyfin_partial.*"count":1.*；.*jellyfin_name_too_long.*"count":1/, '兩個數字不重複算');
    assert.equal(s.progressStatus, page.toasts.at(-1).msg, '提示消失後，進度那行也不能寫完成');
    assert.equal(localStorage.getItem('avlist_last_status'), page.toasts.at(-1).msg);
});
