// 設定頁存檔：改了什麼就存什麼、重開讀回一樣；沒動的東西一樣都不少；存失敗不騙人。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';
import { press } from '../../../shared/__tests__/page-buttons.mjs';

// 這頁看不到、也不該被存檔弄丟的東西（資料夾清單、金鑰、VR…）
const config = () => ({
    translate: { enabled: false, batch_size: 7, gemini: { api_key: 'AIza••••1234', model: 'g1', later: 4 }, ollama: { url: 'http://o', model: 'm', later: 5 }, openai: { base_url: 'http://c', model: 'm', later: 6 }, claude: { model: 'c1', later: 7 }, openai_official: { model: 'o1', later: 8 }, openai_custom: { oca1b2c3d4: { name: '家裡', base_url: 'http://a', model: 'm', use_custom_model: true, api_key: 'sk-g••••5678' } } },
    scraper: { create_folder: true, folder_layers: ['{maker}'], filename_format: '{num}', max_title_length: 50, max_filename_length: 60, video_extensions: ['.mp4'], cover_filename: 'my.jpg' },
    search: { auto_organize: { enabled: true } },
    gallery: { directories: [{ path: '/nas/影片', readonly: true, output_path: '/out' }], path_mappings: { '/nas': 'Z:' }, cover_badges: { later: 9 } },
    general: { theme: 'light', server_mode: false, vr_mode: true },
    ai_services: { image_similar: { api_key: 'sk-i••••1111', later: 1 }, faces: { later: 2 }, tags: { later: 3 }, later: { a: 1 } },   // later＝以後版本才有的欄位
    metatube: { enabled: true, url: 'http://mt', token: 'tok••••9999' },
    sources: ['dmm', 'javbus', 'jav321'].map((id, order) => ({ id, type: 'builtin', enabled: true, order, display_name_key: 'src.' + id, config: {} })),
});

function server(saved = config(), put = (body) => { server.saved = body; return { success: true }; }) {
    server.saved = saved;
    return (method, path, body) => {
        if (path === '/api/config') return method === 'PUT' ? put(body) : { success: true, data: server.saved };
        if (path === '/api/config/format-variables') return { variables: [{ name: '{num}', folder_ok: true }, { name: '{suffix}', folder_ok: false }] };
    };
}
const settle = () => new Promise((r) => setTimeout(r));
async function openSettings(srv, opts) {
    const page = await openPage('settings', srv, opts);
    await page.state.loadConfig();
    return page;
}

// 清單類欄位怎麼改；其餘（開關／數字／文字）自動改。新增清單類欄位要在這裡補一筆。
const LISTS = {
    suffixKeywords: () => ['-4k', '-uc'],
    strmRules: () => [{ local: '/nas', remote: 'smb://nas' }],
    coverBadgeItems: () => ({ uncensored: false }),
    folderLayerList: () => [{ id: 901, value: '{actor}' }, { id: 902, value: '{num}' }],
    openaiGroups: (groups) => groups.map((g) => ({ ...g, name: '公司', baseUrl: 'http://b', model: 'n', useCustomModel: false })),
};
const changed = (key, v) => {
    if (LISTS[key]) return LISTS[key](v);
    if (typeof v === 'boolean') return !v;
    if (typeof v === 'number') return key === 'avlistItemsPerPage' ? 0 : v + 1;   // 0＝「全部」
    assert.equal(typeof v, 'string', `表單多了 ${key}：在 LISTS 補上它要怎麼改`);
    return v + 'x';
};
const shown = (key, v) => (key === 'folderLayerList' ? v.map((l) => l.value) : v);

test('每個設定改了、按存、重開，都跟剛剛一樣', async () => {
    const { state } = await openSettings(server());
    for (const key of Object.keys(state.form)) {
        const v = changed(key, state.form[key]);
        assert.notDeepEqual(shown(key, v), shown(key, state.form[key]), `${key} 沒有真的改到`);
        state.form[key] = v;
    }
    state.openaiUseCustomModel = true;
    state.onDragStart({}, 'jav321');   // 拖到最前面
    state.onDrop({}, 'dmm');
    await state.saveConfig();
    assert.equal(state.isDirty, false, '存完不該還顯示「未儲存」');

    const { state: again } = await openSettings(server(server.saved));
    for (const key of Object.keys(state.form)) assert.deepEqual(shown(key, again.form[key]), shown(key, state.form[key]), `重開後 ${key} 變了`);
    assert.equal(again.openaiUseCustomModel, true);
    assert.deepEqual(again.sources.map((s) => s.id), ['jav321', 'dmm', 'javbus'], '來源順序沒存下來');
});

test('什麼都沒改就按存：資料夾清單、金鑰、其他頁的設定一個都不少', async () => {
    const page = await openSettings(server());
    await page.state.saveConfig();
    const [{ body }] = page.sent('PUT', '/api/config');
    const check = (want, got, at) => {
        if (want === null || typeof want !== 'object') return assert.deepEqual(got, want, `${at} 被改掉了`);
        for (const k of Object.keys(want)) check(want[k], got?.[k], `${at}.${k}`);
    };
    check(config(), body, 'config');
});

test('存不進去要講：紅字、仍算未儲存；選「儲存並離開」也不會走掉；開關與模式不假裝成功', async () => {
    const page = await openSettings(server(config(), () => ({ success: false, error: '磁碟滿了' })));
    const s = page.state;
    const lastToast = () => page.toasts.at(-1)?.type;
    s.init();
    await settle();
    await settle();
    s.form.proxyUrl = 'http://proxy';
    await s.saveConfig();
    assert.match(page.toasts.at(-1).msg, /磁碟滿了/);
    assert.equal(lastToast(), 'error');
    assert.equal(s.isDirty, true, '沒存成功卻當成已經存好');

    assert.equal(page.hooks.beforeLeave('http://x/showcase'), false, '有東西沒存就讓人離開了');
    await press(page, 'settings', 'settings.dirty_modal.save');
    await settle();
    assert.equal(s.dirtyCheckModalOpen && location.href === 'http://x/', true, '沒存成功就離開，剛改的全沒了');

    page.toasts.length = 0;
    await s.setServerMode(true);
    assert.equal(s.serverMode, false);
    assert.equal(lastToast(), 'error', '伺服器模式沒開成，要說');
    page.toasts.length = 0;
    await s.requestExternalManagerChange('jellyfin');
    await s.confirmSwitchMode();
    assert.equal(s.form.externalManager, 'off', '伺服器不肯換模式，畫面不能先換');
    assert.equal(lastToast(), 'error');
});

test('按了就生效的：無碼模式、關縮圖快取（先問）；填一半的路徑規則不送', async () => {
    const page = await openSettings(server({ ...config(), thumbnail_cache_enabled: true }));
    const s = page.state;
    const puts = () => page.sent('PUT', '/api/config');
    s.form.strmRules = [{ local: '/nas', remote: 'smb://nas' }, { local: '/只填左邊', remote: '' }];
    s.uncensoredMode = true;
    await settle();
    assert.equal(puts().length, 1, '按了無碼模式卻沒有存');
    assert.ok(puts()[0].body.sources.every((x) => x.enabled === false));
    assert.deepEqual(puts()[0].body.scraper.strm_path_mappings, { '/nas': 'smb://nas' }, '只填一半的規則送出去了');

    s.form.thumbnailCacheEnabled = false;   // 畫面上的開關先撥過去
    await s.onThumbCacheToggleChange();
    assert.equal(s.thumbCacheDisableConfirmOpen, true);
    s.cancelThumbCacheDisable();
    assert.equal(s.form.thumbnailCacheEnabled, true, '取消了，開關要回到開著');
    assert.equal(puts().length, 1);
    await s.confirmThumbCacheDisable();
    assert.equal(puts()[1].body.thumbnail_cache_enabled, false);
    assert.equal(page.calls.at(-1).path, '/api/gallery/thumb/clear');
});

test('連到別台時，播放器路徑存在這台電腦；這台存失敗就還是未儲存', async () => {
    let reply = { ok: false };
    globalThis.__oaBridgeKind = 'trusted';
    globalThis.pywebview = { api: { local_settings_get: async () => ({ ok: true, player: 'C:/vlc.exe', close_action: 'tray' }), local_settings_save: async (patch) => { reply.got = patch; return reply; } } };
    try {
        const page = await openPage('settings', server());
        page.state.shellMode = 'client';
        await page.state.loadConfig();
        const s = page.state;
        assert.equal(s.form.viewerPlayer, 'C:/vlc.exe');
        s.form.viewerPlayer = 'D:/mpv.exe';
        await s.saveConfig();
        assert.equal(page.sent('PUT', '/api/config')[0].body.showcase?.player, undefined, '這台的路徑不該寫到伺服器');
        assert.equal(s.isDirty && page.toasts.at(-1).type === 'error', true, '這台沒存成功，要說、也還算沒存');
        reply = { ok: true };
        await s.saveConfig();
        assert.deepEqual(reply.got, { player: 'D:/mpv.exe', close_action: 'tray' });
        assert.equal(s.isDirty, false);
    } finally {
        delete globalThis.pywebview;
    }
});
