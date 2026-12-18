// T4a-U1 / T4a-T2 upload gate and UI texture config.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    createUploader, configureUiTexture, uiTexturePx,
    TRAY_TEX_SCALE, OLD_TRAY_TEX_SCALE,
} from '../vr/vr-upload.js';

test('T4a-U1', () => {
    const calls = [];
    const texture = { needsUpdate: false };
    const renderer = {
        initTexture(tex) {
            calls.push({ atNeedsUpdate: tex.needsUpdate, tex });
        },
    };
    const up = createUploader({ renderer, diag: { preUpload: true } });
    up.upload(texture);
    assert.equal(texture.needsUpdate, true);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].atNeedsUpdate, true);
    assert.equal(up.count(), 1);

    const quiet = createUploader({ renderer, diag: { preUpload: false } });
    const t2 = { needsUpdate: false };
    quiet.upload(t2);
    assert.equal(t2.needsUpdate, true);
    assert.equal(calls.length, 1);
    assert.equal(quiet.count(), 1);

    const bare = createUploader({ renderer: {}, diag: { preUpload: true } });
    assert.doesNotThrow(() => bare.upload({ needsUpdate: false }));
});

test('T4a-T2', () => {
    const three = { LinearFilter: 1006, LinearMipmapLinearFilter: 1008, SRGBColorSpace: 'srgb' };
    const texture = {};
    configureUiTexture(texture, three, { mipmaps: false });
    assert.equal(texture.generateMipmaps, false);
    assert.equal(texture.minFilter, 1006);
    assert.equal(texture.colorSpace, 'srgb');

    const withMip = {};
    configureUiTexture(withMip, three, { mipmaps: true });
    assert.equal(withMip.generateMipmaps, true);
    assert.equal(withMip.minFilter, 1008);

    assert.equal(TRAY_TEX_SCALE, 1.4);
    assert.equal(OLD_TRAY_TEX_SCALE, 1.765);
    assert.deepEqual(uiTexturePx({ w: 1088, h: 320 }, 1.4), { w: 1523, h: 448 });
    assert.deepEqual(uiTexturePx({ w: 528, h: 106 }, 1.4), { w: 739, h: 148 });
});
