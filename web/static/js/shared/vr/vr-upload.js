// Non-video texture upload gate + UI texture sizing.
export const TRAY_TEX_SCALE = 1.4;
export const OLD_TRAY_TEX_SCALE = 1.765;
export const UPLOAD_PER_FRAME_WALL = 3;
export const UPLOAD_PER_FRAME_STILL = 2;
/** Must exceed FREEZE_MAX_MS (8s) so INV-U3 freeze window still drains 0. */
export const UPLOAD_STARVE_MS = 10000;

export function uiTexturePx(layout, scale) {
    return {
        w: Math.round(layout.w * scale),
        h: Math.round(layout.h * scale),
    };
}

export function configureUiTexture(texture, three, { mipmaps = false } = {}) {
    texture.generateMipmaps = Boolean(mipmaps);
    texture.minFilter = mipmaps ? three.LinearMipmapLinearFilter : three.LinearFilter;
    texture.magFilter = three.LinearFilter;
    texture.colorSpace = three.SRGBColorSpace;
}

export function createUploader({ renderer, diag }) {
    const preUpload = diag?.preUpload !== false;
    let n = 0;
    function upload(texture) {
        texture.needsUpdate = true;
        if (preUpload) renderer.initTexture?.(texture);
        n += 1;
    }
    return { upload, count() { return n; } };
}

export function createUploadQueue({ uploader }) {
    const q = [];
    let blockedSince = null;
    function enqueue(texture, kind, onDone) {
        q.push({ texture, kind, onDone });
    }
    function drain(now, blocked) {
        if (q.length === 0) { blockedSince = null; return 0; }
        let starving = false;
        if (blocked) {
            if (blockedSince == null) blockedSince = now;
            starving = now - blockedSince >= UPLOAD_STARVE_MS;
        } else {
            blockedSince = null;
        }
        if (blocked && !starving) return 0;
        const limit = q[0].kind === 'still' ? UPLOAD_PER_FRAME_STILL : UPLOAD_PER_FRAME_WALL;
        let n = 0;
        while (n < limit && q.length > 0) {
            const item = q.shift();
            uploader.upload(item.texture);
            item.onDone?.();
            n += 1;
        }
        return n;
    }
    function clear() { q.length = 0; blockedSince = null; }
    function size() { return q.length; }
    return { enqueue, drain, clear, size };
}
