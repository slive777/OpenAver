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
