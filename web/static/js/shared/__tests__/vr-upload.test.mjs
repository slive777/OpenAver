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

test('T9b-W2 blocked wall uploads starve after UPLOAD_STARVE_MS', async () => {
    const { createUploadQueue, UPLOAD_PER_FRAME_WALL, UPLOAD_PER_FRAME_STILL, UPLOAD_STARVE_MS } = await import('../vr/vr-upload.js');
    assert.equal(UPLOAD_PER_FRAME_WALL, 3);
    assert.equal(UPLOAD_PER_FRAME_STILL, 2);
    assert.equal(UPLOAD_STARVE_MS, 10000);
    let uploads = 0;
    const q = createUploadQueue({ uploader: { upload() { uploads += 1; } } });
    for (let i = 0; i < 5; i++) q.enqueue({ i }, 'wall', () => {});
    assert.equal(q.drain(0, true), 0);
    assert.equal(uploads, 0);
    assert.equal(q.drain(9999, true), 0);
    assert.equal(uploads, 0);
    assert.equal(q.drain(10000, true), 3);
    assert.equal(uploads, 3);
    assert.equal(q.size(), 2);

    q.clear();
    uploads = 0;
    for (let i = 0; i < 4; i++) q.enqueue({ i }, 'wall', () => {});
    assert.equal(q.drain(0, true), 0);
    assert.equal(q.drain(5000, false), 3, 'unblocked drains wall ≤3');
    assert.equal(uploads, 3);
    assert.equal(q.drain(6000, true), 0);
    assert.equal(q.drain(15999, true), 0, 'reblock resets starve clock');
    assert.equal(q.drain(16000, true), 1);

    q.clear();
    uploads = 0;
    for (let i = 0; i < 5; i++) q.enqueue({ i }, 'still', () => {});
    assert.equal(q.drain(0, false), 2, 'stills ≤2 per frame');
    assert.equal(uploads, 2);
});
