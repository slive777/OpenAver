import test from 'node:test';
import assert from 'node:assert/strict';
import { strmMappingVisible } from '../strm-mapping-visible.js';

test('strmMappingVisible_mode_table', () => {
    for (const mode of ['jellyfin', 'emby', 'kodi']) {
        assert.equal(strmMappingVisible(mode, [{ readonly: true }]), true, mode);
    }
    for (const mode of ['off', 'unknown']) {
        assert.equal(strmMappingVisible(mode, [{ readonly: true }]), false, mode);
    }
});

test('strmMappingVisible_readonly_rule', () => {
    for (const dirs of [[], [{ readonly: false }], [null], [{ readonly: 'true' }], null, {}]) {
        assert.equal(strmMappingVisible('emby', dirs), false);
    }
    assert.equal(strmMappingVisible('emby', [null, { readonly: false }, { readonly: true }]), true);
});
