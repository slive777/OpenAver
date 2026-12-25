export const FRAMEBUFFER_SCALE = 1.5;
export const FOVEATION = 0;
export const VR_FRAME_RATE = 60;
export const ASSUMED_FRAME_RATE = 90;
export const RATE_WAIT_MS = 3000;

export function applyQuality(xr) {
    xr?.setFramebufferScaleFactor?.(FRAMEBUFFER_SCALE);
    xr?.setFoveation?.(FOVEATION);
}

function guessBaseRate(rates, target) {
    let best = null;
    let bestDiff = Infinity;
    for (const rate of rates) {
        if (rate === target) continue;
        const diff = Math.abs(rate - ASSUMED_FRAME_RATE);
        if (diff < bestDiff) {
            best = rate;
            bestDiff = diff;
        }
    }
    return best;
}

export function createFrameRate(session, target = VR_FRAME_RATE) {
    if (target === null || !session) return () => {};

    let firstNow = null;
    let baseRate = null;
    let requested = false;
    let lastSent = null;

    return (isVr, now) => {
        if (firstNow === null) firstNow = now;
        if (typeof session.updateTargetFrameRate !== 'function' || !session.supportedFrameRates) return;
        const rates = Array.from(session.supportedFrameRates);
        if (!rates.includes(target)) return;
        if (!requested) {
            if (rates.includes(session.frameRate)) baseRate = session.frameRate;
            if (!isVr) return;
            if (baseRate === null) {
                if (now - firstNow < RATE_WAIT_MS) return;
                baseRate = guessBaseRate(rates, target);
                if (baseRate === null) return;
            }
            lastSent = baseRate;
        }
        const want = isVr ? target : baseRate;
        if (want === lastSent) return;
        requested = true;
        lastSent = want;
        try {
            Promise.resolve(session.updateTargetFrameRate(want)).catch(() => {});
        } catch { /* 頭盔拒絕或同步例外時靜默，同一片種不重試 */ }
    };
}
