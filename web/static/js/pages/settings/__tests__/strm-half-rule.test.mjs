import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';
test('播放端路徑替換只填一邊：按存與自動存檔都不送、指到缺的那格；那一區沒顯示就照常存', async () => {
    for (const [external_manager, local, remote, id] of [['jellyfin', '/nas', ' ', 'strmRule1Remote'], ['jellyfin', '', 'smb://n', 'strmRule1Local'], ['off', '/nas', '', undefined]]) {
        const data = { translate: {}, general: {}, search: {}, gallery: {}, sources: [], scraper: { external_manager, folder_layers: [], video_extensions: [] } };
        const page = await openPage('settings', (m, p) => p === '/api/config' ? { success: true, data } : undefined), s = page.state, shown = [];
        s.$dispatch = (name, detail) => name === 'settings:reveal-field' && shown.push(detail.id); await s.loadConfig();
        Object.assign(s, { scannerDirectories: [{ path: '/nas', readonly: true }] }).form.strmRules = [{ local: '', remote: '' }, { local, remote }];
        await s.saveConfig(); s.uncensoredMode = true; await new Promise((r) => setTimeout(r));   // 撥開關的自動存檔
        assert.deepEqual([page.sent('PUT', '/api/config').length, shown[0], s.form.strmRules[1], page.toasts[0].type, s.isDirty], [id ? 0 : 2, id, { local, remote }, id ? 'error' : 'success', !!id], external_manager);
    }
});
