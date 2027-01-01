// 存資料夾清單：只動清單，不蓋掉別的分頁剛改的設定；讀不到現在的設定就不存。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';

const before = { translate: { openai: { base_url: 'http://old/v1' } }, gallery: { workers: 2, directories: [{ path: '/a' }] } };
const after = { translate: { openai: { base_url: 'http://new/v1' }, openai_custom: { oc0123abcd: { name: 'X' } } }, gallery: { workers: 2, output_dir: '/out', directories: [{ path: '/a' }] } };

async function addFolderWhile(readNow) {
    let reading = { success: true, data: before, resolved: { gallery_output_path: '/resolved' } };
    const page = await openPage('scanner', (method, path) => (path === '/api/config' ? (method === 'PUT' ? { success: true } : reading) : undefined));
    await page.state.loadConfig();
    page.state.addFolderPath('/newdir');
    const prior = structuredClone({ configDirty: page.state.configDirty, folderSnapshot: page.state.folderSnapshot, config: page.state.config });
    reading = readNow;
    return { page, prior, saved: await page.state.saveConfig() };
}

test('save_config_uses_fresh_snapshot', async () => {
    const { page, saved } = await addFolderWhile({ success: true, data: after, resolved: {}, cf_window_proxy_restart_needed: false });
    const [{ body }] = page.sent('PUT', '/api/config');
    assert.equal(saved, true);
    assert.deepEqual(body, { ...after, gallery: { ...after.gallery, directories: [{ path: '/a' }, { path: '/newdir', readonly: false, output_path: '' }] } });
    assert.equal(page.state.isFolderDirty, false);
    assert.equal(page.state.configDirty, false);
    assert.deepEqual(page.state.config, body);
    assert.deepEqual(page.toasts.map((x) => [x.msg, x.type]), [['scanner.toast.config_saved', 'success']]);
    assert.deepEqual(page.events, ['media-probe-refresh']);
});

test('save_config_get_failure_sends_no_put', async () => {
    const { page, prior, saved } = await addFolderWhile({ success: false, error: 'boom' });
    assert.equal(saved, false);
    assert.deepEqual({ configDirty: page.state.configDirty, folderSnapshot: page.state.folderSnapshot, config: page.state.config }, prior);
    assert.equal(page.sent('PUT', '/api/config').length, 0);
    assert.equal(page.state.isFolderDirty, true);
    assert.deepEqual(page.toasts.map((x) => x.type), ['error']);
});
