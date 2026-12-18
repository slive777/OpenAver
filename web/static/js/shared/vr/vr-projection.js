// TASK-223-T5b：平面／180° 投影判定（純邏輯）。

/** @param {number} w @param {number} h @returns {'180'|'flat'} */
export function detectProjection(w, h) {
    if (!Number.isFinite(h) || h === 0) return 'flat';
    const ratio = w / h;
    return w >= 2560 && ratio >= 1.9 && ratio <= 2.1 ? '180' : 'flat';
}
