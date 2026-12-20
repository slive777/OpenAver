// 字幕擺位與跟隨（純函式，不 import three）。
import { TRAY_CANVAS, TRAY_DIST_M, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { D_FIXED } from './vr-view.js';

export const SUB = Object.freeze({
    vrDistM: 1.4,
    flatDistM: D_FIXED,
    firstLineCenterDeg: 12.5,
    fontDeg: 2.0,
    lineStepDeg: 2.6,
    bottomPadDeg: 0.4,
    maxWidthDeg: 37,
    maxLines: 5,
    pxPerDeg: 28,
    followDeadDeg: 30,
    followSettleDeg: 2,
    followTauMs: 250,
    flatBottomGapDeg: 1.5,
    flatMaxBottomDeg: 20,
    trayGapM: 0.03,
    strokeDeg: 0.3,
});

export const RIG_BOTTOM_DEG = SUB.firstLineCenterDeg + SUB.lineStepDeg / 2 + SUB.bottomPadDeg;

const NO_LINE_START = new Set([...'，。、！？；：」』）,.!?;:)']);
const ALNUM = /^[A-Za-z0-9]$/;
const rad = d => d * Math.PI / 180;
const deg = r => r * 180 / Math.PI;
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const wrapPi = a => Math.atan2(Math.sin(a), Math.cos(a));

export function blockHeightDeg(n) {
    return clamp(n, 1, SUB.maxLines) * SUB.lineStepDeg + SUB.bottomPadDeg;
}

export function sizeM(angleDeg, distM) {
    return 2 * distM * Math.tan(rad(angleDeg) / 2);
}

export function flatBottomDeg(W, aspect) {
    const a = (Number.isFinite(aspect) && aspect > 0) ? aspect : 9 / 16;
    return Math.min(deg(Math.atan((W * a / 2) / SUB.flatDistM)) - SUB.flatBottomGapDeg, SUB.flatMaxBottomDeg);
}

export function wrapSentences(sentences, measure, maxWidthPx, maxLines = SUB.maxLines) {
    const lines = [];
    for (const sentence of sentences || []) {
        for (const raw of String(sentence).split('\n')) {
            if (!raw) continue;
            let cur = '';
            for (const ch of raw) {
                if (cur && measure(cur + ch) > maxWidthPx) {
                    if (NO_LINE_START.has(ch)) {
                        let idx = cur.length - 1;
                        while (idx > 0 && NO_LINE_START.has(cur[idx])) idx -= 1;
                        if (ALNUM.test(cur[idx])) {
                            while (idx > 0 && ALNUM.test(cur[idx - 1])) idx -= 1;
                        }
                        if (idx > 0) {
                            lines.push(cur.slice(0, idx).trimEnd());
                            cur = cur.slice(idx).trimStart() + ch;
                        } else {
                            lines.push(cur);
                            cur = ch;
                        }
                        continue;
                    }
                    const prevCh = cur[cur.length - 1];
                    const lastSpace = cur.lastIndexOf(' ');
                    if (ALNUM.test(prevCh) && ALNUM.test(ch) && lastSpace > 0) {
                        lines.push(cur.slice(0, lastSpace).trimEnd());
                        cur = cur.slice(lastSpace + 1) + ch;
                    } else if (ch === ' ') {
                        lines.push(cur.trimEnd());
                        cur = '';
                    } else {
                        lines.push(cur.trimEnd());
                        cur = ch;
                    }
                } else {
                    cur += ch;
                }
            }
            if (cur) lines.push(cur);
        }
    }
    return lines.length > maxLines ? lines.slice(-maxLines) : lines;
}

export function pickPlacement(s) {
    if (!s.enabled) return 'hidden';
    if (!s.hasCue) return 'hidden';
    if (!s.switchIdle || s.phase !== 'playing') return 'hidden';
    if (s.wallsOpen) return 'hidden';
    if (s.ccOpen) return 'hidden';
    if (s.hudMode != null) return 'hidden';
    if (s.trayVisible) return 'tray';
    if (s.isVr) return 'rig';
    return 'screen';
}

export function poseFor(placement, { isVr, W, aspect, scale }) {
    const s = (Number.isFinite(scale) && scale > 0) ? scale : 1;
    if (placement === 'rig') {
        return { kind: 'rig', distM: SUB.vrDistM, bottomDeg: RIG_BOTTOM_DEG, scale: s };
    }
    if (placement === 'tray') {
        const trayH = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
        const refDist = isVr ? SUB.vrDistM : SUB.flatDistM;
        return { kind: 'tray', localY: trayH / 2 + SUB.trayGapM, scale: s * TRAY_DIST_M / refDist };
    }
    return { kind: 'screen', distM: SUB.flatDistM, bottomDeg: flatBottomDeg(W, aspect), scale: s };
}

function greatCircleDeg(a, b) {
    const dot = Math.sin(a.pitch) * Math.sin(b.pitch)
        + Math.cos(a.pitch) * Math.cos(b.pitch) * Math.cos(a.yaw - b.yaw);
    return deg(Math.acos(clamp(dot, -1, 1)));
}

export function createFollow() {
    let rig = null;
    let following = false;
    let snapNext = true;
    let lastNow = null;

    function step({ trayVisible, isVr, head, now }) {
        if (trayVisible || !isVr || !head) {
            snapNext = true;
            lastNow = now;
            return rig;
        }
        if (snapNext || !rig) {
            rig = { yaw: head.yaw, pitch: head.pitch };
            following = false;
            snapNext = false;
            lastNow = now;
            return rig;
        }
        const angleDeg = greatCircleDeg(rig, head);
        const start = angleDeg > SUB.followDeadDeg;
        if (start) following = true;
        if (following && angleDeg < SUB.followSettleDeg) following = false;
        const dt = lastNow == null ? 0 : Math.max(0, now - lastNow);
        lastNow = now;
        if (following) {
            const alpha = 1 - Math.exp(-dt / SUB.followTauMs);
            rig = {
                yaw: rig.yaw + alpha * wrapPi(head.yaw - rig.yaw),
                pitch: rig.pitch + alpha * (head.pitch - rig.pitch),
            };
        }
        return rig;
    }

    return { step };
}
