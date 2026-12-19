import { DEFAULT_VIEW } from './vr-view.js';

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
