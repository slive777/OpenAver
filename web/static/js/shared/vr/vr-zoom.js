import { DEFAULT_VIEW, W_MIN, W_MAX, ZOOM_VR_MIN, ZOOM_VR_MAX } from './vr-view.js';

export const ZOOM_LABEL_MS = 100;
export const ZOOM_HINT_MS = 800;

export function zoomLabel(view, vr) {
    const value = vr ? view.Z : view.W;
    const preset = vr ? DEFAULT_VIEW.Z : DEFAULT_VIEW.W;
    const off = value !== preset;
    let percent = Math.round(value / preset * 100);
    if (off && percent === 100) percent = value > preset ? 101 : 99;
    return { text: `${percent}%`, off };
}

export function resetZoom(view, vr) {
    return vr ? { ...view, Z: DEFAULT_VIEW.Z } : { ...view, W: DEFAULT_VIEW.W };
}

export function createZoomFeedback() {
    let lastUpdate = -Infinity, touched = -Infinity, label = null;
    return {
        touch(now) { touched = now; },
        read(view, vr, now) {
            if (label === null || now - lastUpdate >= ZOOM_LABEL_MS) {
                label = zoomLabel(view, vr);
                lastUpdate = now;
            }
            return { ...label, hint: now - touched < ZOOM_HINT_MS ? label.text : null };
        },
    };
}

export function zoomStepView(view, vr, dir) {
    const grid = vr ? Array.from({ length: 9 }, (_, i) => 70 + i * 10)
        : [36, ...Array.from({ length: 20 }, (_, i) => 40 + i * 20)];
    const pct = vr ? view.Z * 100 : view.W / DEFAULT_VIEW.W * 100;
    const next = dir > 0 ? grid.find(n => n > pct + 1e-6)
        : grid.findLast(n => n < pct - 1e-6);
    if (next === undefined) return { ...view };
    const value = next === 100 ? (vr ? DEFAULT_VIEW.Z : DEFAULT_VIEW.W)
        : vr ? Math.min(ZOOM_VR_MAX, Math.max(ZOOM_VR_MIN, next / 100))
            : Math.min(W_MAX, Math.max(W_MIN, next / 100 * DEFAULT_VIEW.W));
    return vr ? { ...view, Z: value } : { ...view, W: value };
}
