import { test } from 'node:test';
import assert from 'node:assert/strict';
import { classifySource } from '../vr/vr-source.js';

test('T2a-classify 換頭盔時按來源能力分類', () => {
    const pad = (n = 6, axes = 4, mapping = 'xr-standard') => ({ buttons: Array(n), axes: Array(axes), mapping });
    for (const name of ['oculus-touch', 'valve-index', 'windows-mixed-reality', 'htc-vive', 'vive-focus']) {
        assert.deepEqual(classifySource({ profiles: [name], gamepad: pad() }),
            { kind: 'pad', hand: false, thumb: false, stick: true, a: true, b: true, gamepad: true });
    }
    for (const hand of [undefined, {}]) {
        assert.equal(classifySource({ profiles: ['oculus-hand'], hand, gamepad: pad(10, 0) }).kind, 'thumb');
    }
    for (const profile of ['oculus-hand', 'generic-hand-select-grasp', 'vendor-fixed-hand']) {
        assert.equal(classifySource({ profiles: [profile], gamepad: pad(5, 0) }).kind, 'tap');
    }
    assert.equal(classifySource({ profiles: ['handheld-foo'], gamepad: pad() }).kind, 'pad');
    assert.deepEqual(classifySource({}), { kind: 'tap', hand: false, thumb: false, stick: false, a: false, b: false, gamepad: false });
    assert.equal(classifySource({ gamepad: pad(5) }).b, false);
    assert.equal(classifySource({ gamepad: pad(6, 4, '') }).stick, true);
});

import { createActiveSourcePicker, helpSpec } from '../vr/vr-source.js';
test('T2b-help-combos', () => {
    const pad = (n, axes = 4) => ({ buttons: Array(n), axes: Array(axes), mapping: 'xr-standard' });
    const index = classifySource({ gamepad: pad(5) }), wmr = classifySource({ gamepad: pad(4) });
    const hand = classifySource({ profiles: ['oculus-hand'], hand: {}, gamepad: pad(10, 0) });
    const full = classifySource({ gamepad: pad(6) }), pick = createActiveSourcePicker();
    const keys = info => helpSpec(info, true).map(pair => pair[0]);
    assert.ok(!keys(pick([index, null], 0)).includes('showcase.vr_player.help_key_exit'));
    assert.ok(!keys(pick([null, null], null)).includes('showcase.vr_player.help_key_exit'));
    assert.equal(helpSpec(createActiveSourcePicker()([null, null], null), true).length, 6);
    const wk = keys(pick([wmr, null], 0));
    assert.ok(wk.includes('showcase.vr_player.help_key_seek') && wk.includes('showcase.vr_player.help_key_tap_tray'));
    assert.ok(!wk.includes('showcase.vr_player.help_key_tray'));
    const hk = keys(pick([hand, null], 0));
    assert.ok(hk.includes('showcase.vr_player.help_key_thumb_tap') && !hk.includes('showcase.vr_player.help_key_exit'));
    assert.equal(pick([wmr, full], 0), wmr);
    assert.equal(pick([wmr, full], null), full);
});
