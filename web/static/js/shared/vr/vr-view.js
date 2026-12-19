// TASK-224a-T2：視角純函式（拖角度／縮放／彎度／記憶正規化）。

export const TAP_MOVE_RAD = 0.06;
export const TILT_LIMIT = 1.5;
export const ZOOM_RATE = 0.9;
export const W_MIN = 1.2;
export const W_MAX = 14;
export const D_FIXED = 3;
export const ZOOM_VR_MIN = 0.7;
export const ZOOM_VR_MAX = 1.5;
export const ZOOM_VR_RATE = 0.35;
export const DEFAULT_VIEW = { curve: 2, W: 10 / 3, Z: 1 };
/** @param {number} Z @param {number} y @param {number} dtMs */
export function stepZoomVr(Z, y, dtMs) {
    // XR 幀時間戳偶發回退；負 dt 會在夾限附近抖動，永遠到不了 MAX
    const dtSec = Math.min(0.1, Math.max(0, dtMs / 1000));
    return clamp(Z * Math.exp(-y * ZOOM_VR_RATE * dtSec), ZOOM_VR_MIN, ZOOM_VR_MAX);
}

function clamp(n, lo, hi) {
    return Math.min(hi, Math.max(lo, n));
}

function wrapPi(a) {
    return Math.atan2(Math.sin(a), Math.cos(a));
}

/** @param {{x:number,y:number,z:number}} v */
export function dirOf({ x, y, z }) {
    return { yaw: Math.atan2(-x, -z), pitch: Math.asin(clamp(y, -1, 1)) };
}

/** @param {{yaw:number,pitch:number}} dir @param {{yaw:number,tilt:number}} view */
export function beginDrag(dir, { yaw, tilt }) {
    return { yaw: dir.yaw, pitch: dir.pitch, startYaw: yaw, startTilt: tilt };
}

/** @param {{yaw:number,pitch:number,startYaw:number,startTilt:number}} grab @param {{yaw:number,pitch:number}} dir */
export function dragMove(grab, dir) {
    const dyaw = wrapPi(dir.yaw - grab.yaw);
    const dpitch = dir.pitch - grab.pitch;
    return {
        yaw: grab.startYaw + dyaw,
        tilt: clamp(grab.startTilt + dpitch, -TILT_LIMIT, TILT_LIMIT),
        moved: Math.hypot(dyaw, dpitch) >= TAP_MOVE_RAD,
    };
}

/** @param {number} W @param {number} y @param {number} dtMs */
export function stepZoom(W, y, dtMs) {
    const dtSec = Math.min(0.1, dtMs / 1000);
    return clamp(W * Math.exp(-y * ZOOM_RATE * dtSec), W_MIN, W_MAX);
}

/** @param {number} curve */
export function nextCurve(curve) {
    const c = (curve === 0 || curve === 1 || curve === 2) ? curve : DEFAULT_VIEW.curve;
    return (c + 1) % 3;
}

/** @param {unknown} raw */
export function normalizeView(raw) {
    if (!raw || typeof raw !== 'object') return { ...DEFAULT_VIEW };
    const curve = (raw.curve === 0 || raw.curve === 1 || raw.curve === 2) ? raw.curve : DEFAULT_VIEW.curve;
    const W = typeof raw.W === 'number' && Number.isFinite(raw.W)
        ? clamp(raw.W, W_MIN, W_MAX)
        : DEFAULT_VIEW.W;
    const Z = typeof raw.Z === 'number' && Number.isFinite(raw.Z)
        ? clamp(raw.Z, ZOOM_VR_MIN, ZOOM_VR_MAX)
        : DEFAULT_VIEW.Z;
    return { curve, W, Z };
}
