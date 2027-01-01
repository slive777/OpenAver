import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';
const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s, c, next) { return next(s.startsWith('@/') ? ${JSON.stringify(root)} + s.slice(2) : s, c); }`)}`, import.meta.url);
const { describeVrStatus, settingsVrMode } = await import('../state-vr-mode.js');

test('test_vr_status_shows_url_when_running', () => {
    assert.equal(describeVrStatus({ available: true, running: true, url: 'https://example:8443', can_edit: true }).url, 'https://example:8443');
    assert.equal(describeVrStatus({ running: false, url: 'https://example:8443' }).url, null);
});
test('test_vr_status_hidden_when_unavailable', () => {
    assert.equal(describeVrStatus({ available: true }).visible, true);
    assert.equal(describeVrStatus({ available: false }).visible, false);
    assert.equal(describeVrStatus(null).visible, false);
});
test('test_vr_status_disabled_without_edit_permission', () => {
    const view = describeVrStatus({ available: true, can_edit: false, error: 'port_in_use' });
    assert.equal(view.disabled, true);
    assert.equal(view.canSwap, false);
});
test('vr_switch_bounces_back_when_server_refuses', async () => {
    const vr = settingsVrMode();
    globalThis.fetch = async (_url, opts) => (opts ? { ok: false, status: 403 } : { ok: true, json: async () => ({ available: true, enabled: false, can_edit: true }) });
    const target = { checked: true };
    await vr.vrChange({ target });
    assert.equal(target.checked, false);
    assert.equal(vr.vrError, 'settings.vr_mode.err_forbidden');
});
