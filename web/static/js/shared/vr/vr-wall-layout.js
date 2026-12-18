// TASK-224b-T8：牆角度版面／擺位／命中／海報 UV（純邏輯；接線在後續卡）。

import { focalCellObjectPosition } from '../focal.js';

export const WALL_DIST_M = 1.5;
export const STILLS_DIST_M = 1.6;
export const WALL_BOTTOM_DEG = -13;
/** 同 theme.css --poster-crop-ratio */
export const POSTER_RATIO = 0.71;
export const STILLS_MAX = 18;

const STILLS_GAP_X = 0.8;

const KINDS = {
    vr: {
        maxCount: 12, maxCols: 4,
        slotW: 14, slotH: 10.5, labelH: 3.0, gapX: 1.0, gapY: 0.8,
        distM: WALL_DIST_M,
    },
    flat: {
        maxCount: 12, maxCols: 6,
        slotW: 10.5, slotH: 14.8, labelH: 3.0, gapX: 0.8, gapY: 0.8,
        distM: WALL_DIST_M,
    },
    stills: {
        maxCount: STILLS_MAX, maxCols: 6,
        slotW: 26, slotH: 26 / 1.5, labelH: 0, gapX: STILLS_GAP_X, gapY: 1.0,
        distM: STILLS_DIST_M,
    },
};

function emptyBoard() {
    return { azMin: 0, azMax: 0, elMin: 0, elMax: 0 };
}

function clampCount(kind, count) {
    const n = Math.trunc(Number(count) || 0);
    if (n <= 0) return 0;
    return Math.min(n, KINDS[kind].maxCount);
}

/**
 * 欄中心對稱於 azimuth 0；末排不滿靠左；cols＝min(張數, 最大欄數) 使少張整塊置中。
 */
export function layoutWall(kind, count) {
    const cfg = KINDS[kind];
    if (!cfg) {
        return { kind, distM: 0, cols: 0, rows: 0, cards: [], board: emptyBoard() };
    }
    const n = clampCount(kind, count);
    if (n === 0) {
        return { kind, distM: cfg.distM, cols: 0, rows: 0, cards: [], board: emptyBoard() };
    }
    const cols = Math.min(n, cfg.maxCols);
    const rows = Math.ceil(n / cols);
    const rowBoxH = cfg.slotH + cfg.labelH;
    const boardW = cols * cfg.slotW + (cols - 1) * cfg.gapX;
    const boardH = rows * rowBoxH + (rows - 1) * cfg.gapY;
    const azLeft = boardW / 2;
    const elBottom = WALL_BOTTOM_DEG;
    const elTop = elBottom + boardH;
    const cards = [];
    for (let i = 0; i < n; i++) {
        const row = Math.floor(i / cols);
        const col = i % cols;
        const azMax = azLeft - col * (cfg.slotW + cfg.gapX);
        const azMin = azMax - cfg.slotW;
        const rowTop = elTop - row * (rowBoxH + cfg.gapY);
        const imageElMax = rowTop;
        const imageElMin = rowTop - cfg.slotH;
        const image = { azMin, azMax, elMin: imageElMin, elMax: imageElMax };
        let label = null;
        let boxElMin = imageElMin;
        if (cfg.labelH > 0) {
            label = { azMin, azMax, elMin: imageElMin - cfg.labelH, elMax: imageElMin };
            boxElMin = label.elMin;
        }
        const box = { azMin, azMax, elMin: boxElMin, elMax: imageElMax };
        const id = kind === 'stills' ? 'still' : `sim:${i}`;
        cards.push({ id, index: i, col, row, box, image, label });
    }
    const board = {
        azMin: -azLeft,
        azMax: azLeft,
        elMin: elBottom,
        elMax: elTop,
    };
    return { kind, distM: cfg.distM, cols, rows, cards, board };
}

export function cardPose(rect, distM) {
    const az0 = ((rect.azMin + rect.azMax) / 2) * Math.PI / 180;
    const el0 = ((rect.elMin + rect.elMax) / 2) * Math.PI / 180;
    const dAz = (rect.azMax - rect.azMin) * Math.PI / 180;
    const dEl = (rect.elMax - rect.elMin) * Math.PI / 180;
    const horiz = Math.cos(el0) * distM;
    return {
        position: {
            x: -Math.sin(az0) * horiz,
            y: Math.sin(el0) * distM,
            z: -Math.cos(az0) * horiz,
        },
        // +Z 法線朝原點：elevation 正 → Rx 正
        rotation: { x: el0, y: az0, z: 0 },
        order: 'YXZ',
        widthM: 2 * distM * Math.tan(dAz / 2),
        heightM: 2 * distM * Math.tan(dEl / 2),
    };
}

export function wallPose(anchor) {
    return {
        position: { x: anchor.head.x, y: anchor.head.y, z: anchor.head.z },
        rotation: { x: anchor.pitch, y: anchor.yaw, z: 0 },
        order: 'YXZ',
    };
}

function inRect(rect, az, el) {
    return az >= rect.azMin && az <= rect.azMax && el >= rect.elMin && el <= rect.elMax;
}

export function hitWall(layout, azDeg, elDeg) {
    if (!layout || !layout.board) return null;
    for (const card of layout.cards) {
        if (inRect(card.box, azDeg, elDeg)) return card.id;
    }
    if (inRect(layout.board, azDeg, elDeg)) return 'wall';
    return null;
}

function parseFocalPercent(video, imgAspect, ratio) {
    const s = focalCellObjectPosition(video, imgAspect, ratio);
    if (typeof s !== 'string') return null;
    const m = /^([\d.]+)%/.exec(s);
    if (!m) return null;
    const p = Number(m[1]);
    return Number.isFinite(p) ? p : null;
}

export function posterUvWindow(kind, imgAspect, video, ratio = POSTER_RATIO) {
    const full = { repeat: { x: 1, y: 1 }, offset: { x: 0, y: 0 } };
    // 非 flat（含 vr／stills）或無效比例 → 整張；產品預設右裁見 t=1
    if (kind !== 'flat' || !(Number.isFinite(imgAspect) && imgAspect > 0)) return full;
    const r = Number.isFinite(ratio) && ratio > 0 ? ratio : POSTER_RATIO;
    if (imgAspect > r) {
        const rx = r / imgAspect;
        const p = parseFocalPercent(video, imgAspect, r);
        const t = p == null ? 1 : p / 100;
        return { repeat: { x: rx, y: 1 }, offset: { x: t * (1 - rx), y: 0 } };
    }
    const ry = imgAspect / r;
    return { repeat: { x: 1, y: ry }, offset: { x: 0, y: (1 - ry) / 2 } };
}
