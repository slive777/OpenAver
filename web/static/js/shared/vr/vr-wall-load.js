// TASK-224b-T9b：牆圖載入器與標籤／星 canvas 繪製。
import { TRAY_TEX_SCALE } from './vr-upload.js';
import { cardLabelLines, fitLabel } from './vr-work.js';

export const WALL_FETCH_PARALLEL = 3;
export const WALL_FETCH_TIMEOUT_MS = 15000;
export const LABEL_H_PX = 61;
export const LABEL_W_VR = 287;
export const LABEL_W_FLAT = 215;

async function defaultLoadImage(url) {
    const img = new Image();
    img.decoding = 'async';
    img.src = url;
    await img.decode();
    return img;
}

export function createWallLoader({
    loadImage,
    fetchImage = globalThis.fetch,
    makeBitmap = globalThis.createImageBitmap,
    maxParallel = WALL_FETCH_PARALLEL,
    timeoutMs = WALL_FETCH_TIMEOUT_MS,
    setTimer = (fn, ms) => setTimeout(fn, ms),
    clearTimer = (timer) => clearTimeout(timer),
} = {}) {
    let bitmapTail = Promise.resolve();
    const loadSource = loadImage || (async (url, { maxW } = {}, isCurrent) => {
        if (!makeBitmap) return defaultLoadImage(url);
        const response = await fetchImage(url);
        if (!response.ok) throw new Error("image fetch failed");
        const blob = await response.blob();
        let release;
        const previous = bitmapTail;
        bitmapTail = new Promise(resolve => { release = resolve; });
        await previous;
        try {
            if (!isCurrent()) throw new Error('cancelled');
            const options = { imageOrientation: "flipY", premultiplyAlpha: "none", colorSpaceConversion: "none" };
            const original = await makeBitmap(blob, options);
            if (!maxW || original.width <= maxW) return original;
            original.close();
            if (!isCurrent()) throw new Error('cancelled');
            return await makeBitmap(blob, { ...options, resizeWidth: maxW, resizeQuality: "high" });
        } finally {
            release();
        }
    });
    let gen = 0;
    let active = 0;
    let epoch = 0;
    const wait = [];

    function bump() {
        gen += 1;
        epoch += 1;
        active = 0;
        const abandoned = wait.splice(0);
        for (const job of abandoned) job.finish({ ok: false, reason: 'cancelled' });
    }

    function pump() {
        while (active < maxParallel && wait.length > 0) {
            const job = wait.shift();
            if (job.g !== gen) {
                job.finish({ ok: false, reason: 'cancelled' });
                continue;
            }
            active += 1;
            const myEpoch = epoch;
            let done = false;
            const finish = (result) => {
                if (done) return;
                done = true;
                if (myEpoch === epoch) active -= 1;
                job.finish(result);
                if (myEpoch === epoch) pump();
            };
            const timer = setTimer(() => finish({ ok: false, reason: 'timeout' }), timeoutMs);
            Promise.resolve()
                .then(() => loadSource(job.url, job.options, () => !done && job.g === gen))
                .then((image) => {
                    clearTimer(timer);
                    if (done || job.g !== gen) {
                        image?.close?.();
                        finish({ ok: false, reason: 'cancelled' });
                        return;
                    }
                    finish({ ok: true, image });
                }, () => {
                    clearTimer(timer);
                    finish({ ok: false, reason: 'error' });
                });
        }
    }

    function load(url, options) {
        const g = gen;
        return new Promise((resolve) => {
            wait.push({
                url,
                options,
                g,
                finish(result) {
                    if (g !== gen) {
                        result?.image?.close?.();
                        resolve({ ok: false, reason: 'cancelled' });
                        return;
                    }
                    resolve(result);
                },
            });
            pump();
        });
    }

    return { load, bump, active: () => active };
}

/** Draw two-line card label; returns the canvas. */
export function paintLabel({ makeCanvas, measureText, item, more, kind }) {
    const widthLayout = kind === 'flat' ? LABEL_W_FLAT : LABEL_W_VR;
    const lines = cardLabelLines(item, more);
    const fit = fitLabel(lines, widthLayout, measureText, { maxPx: 26, minPx: 22 });
    const w = Math.round(widthLayout * TRAY_TEX_SCALE);
    const h = Math.round(LABEL_H_PX * TRAY_TEX_SCALE);
    const canvas = makeCanvas();
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(TRAY_TEX_SCALE, 0, 0, TRAY_TEX_SCALE, 0, 0);
    ctx.clearRect(0, 0, widthLayout, LABEL_H_PX);
    ctx.fillStyle = 'rgba(255,255,255,0.92)';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = `${fit.fontPx}px sans-serif`;
    const n = fit.lines.length || 1;
    for (let i = 0; i < fit.lines.length; i++) {
        ctx.fillText(fit.lines[i], widthLayout / 2, LABEL_H_PX * ((i + 0.5) / n));
    }
    return canvas;
}

/** Filled 5-point star; returns the canvas (one per tier, shared). */
export function paintStar({ makeCanvas, color, size = 64 }) {
    const canvas = makeCanvas();
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, size, size);
    const cx = size / 2, cy = size / 2, r = size * 0.42, ri = r * 0.4;
    ctx.beginPath();
    for (let i = 0; i < 10; i++) {
        const a = -Math.PI / 2 + i * Math.PI / 5;
        const rad = i % 2 === 0 ? r : ri;
        const x = cx + Math.cos(a) * rad, y = cy + Math.sin(a) * rad;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineJoin = 'round';
    ctx.lineWidth = 2 * (size / 64);
    ctx.strokeStyle = 'rgba(0,0,0,0.55)';
    ctx.stroke();
    return canvas;
}
