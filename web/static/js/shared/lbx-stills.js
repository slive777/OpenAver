/**
 * lbx-stills.js — 劇照純邏輯（無 DOM／window／gsap；TASK-222-T3a）
 *
 * clampIdx／stepIdx、shouldExpand、createStillsLoader、縮圖排捲動目標。
 * 動畫與 DOM 在 T3b 的 lbx-stills-motion.js。
 */

/** @param {number} idx @param {number} n */
export function clampIdx(idx, n) {
    if (n <= 0) return 0;
    return Math.min(Math.max(idx, 0), n - 1);
}

/** @param {number} idx @param {number} dir @param {number} n */
export function stepIdx(idx, dir, n) {
    if (n <= 0) return 0;
    const next = idx + dir;
    return Math.min(Math.max(next, 0), n - 1);
}

/** ar < 1.3 → 展開外框到 1.5（CD-222-6） */
export function shouldExpand(ar) {
    return typeof ar === 'number' && Number.isFinite(ar) && ar < 1.3;
}

/**
 * 縮圖排 rail 捲動目標（純算術；POC mark() 公式）。
 * @param {number} cellLeft 選中格 offsetLeft
 * @param {number} cellWidth 選中格寬
 * @param {number} railClientWidth rail.clientWidth
 * @param {number} railScrollWidth rail.scrollWidth
 */
export function railScrollLeft(cellLeft, cellWidth, railClientWidth, railScrollWidth) {
    const max = Math.max(0, railScrollWidth - railClientWidth);
    const ideal = cellLeft - (railClientWidth - cellWidth) / 2;
    return Math.max(0, Math.min(ideal, max));
}

/**
 * 換張載圖控制器（CD-222-7）。
 * @param {{ load: (src: string) => Promise<{ok: boolean, node?: unknown}>, mount: (spec: object) => void }} opts
 */
export function createStillsLoader({ load, mount }) {
    let generation = 0;

    return {
        request(src, dir) {
            const gen = ++generation;
            Promise.resolve(load(src)).then((result) => {
                if (gen !== generation) return;
                if (result && result.ok) {
                    mount({ ok: true, node: result.node, src, dir });
                } else {
                    mount({ ok: false, src, dir });
                }
            });
        },

        reset() {
            generation += 1;
        },
    };
}
