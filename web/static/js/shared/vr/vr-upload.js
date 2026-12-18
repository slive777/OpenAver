// Non-video texture upload gate + UI texture sizing.
export const TRAY_TEX_SCALE = 1.4;
export const OLD_TRAY_TEX_SCALE = 1.765;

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
