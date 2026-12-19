// TASK-224b-T8／T9b：牆角度版面／擺位／命中／海報 UV／圓柱底板（純邏輯）。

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
 * 每卡 distM＝layout.distM/cos(el0)，把卡放到水平半徑固定的圓柱面，避免上排擠在一起。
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
        const el0 = ((box.elMin + box.elMax) / 2) * Math.PI / 180;
        const distM = cfg.distM / Math.cos(el0);
        const id = kind === 'stills' ? 'still' : `sim:${i}`;
        cards.push({ id, index: i, col, row, box, image, label, distM });
    }
    const board = {
        azMin: -azLeft,
        azMax: azLeft,
        elMin: elBottom,
        elMax: elTop,
    };
    return { kind, distM: cfg.distM, cols, rows, cards, board };
}

/**
 * sizeDistM → 寬高；placeDistM → 位置（預設＝sizeDistM＝舊球面）。
 * 圓柱：placeDistM＝layout.distM/cos(el0) → 水平半徑＝layout.distM。
 * （tilt／等比縮放改由 cardPlane 的 k 統一處理，此處不再縮寬。）
 */
export function cardPose(rect, sizeDistM, placeDistM = sizeDistM) {
    const az0 = ((rect.azMin + rect.azMax) / 2) * Math.PI / 180;
    const el0 = ((rect.elMin + rect.elMax) / 2) * Math.PI / 180;
    const dAz = (rect.azMax - rect.azMin) * Math.PI / 180;
    const dEl = (rect.elMax - rect.elMin) * Math.PI / 180;
    const horiz = Math.cos(el0) * placeDistM;
    return {
        position: {
            x: -Math.sin(az0) * horiz,
            y: Math.sin(el0) * placeDistM,
            z: -Math.cos(az0) * horiz,
        },
        // +Z 法線朝原點：elevation 正 → Rx 正
        rotation: { x: el0, y: az0, z: 0 },
        order: 'YXZ',
        widthM: 2 * sizeDistM * Math.tan(dAz / 2),
        heightM: 2 * sizeDistM * Math.tan(dEl / 2),
    };
}

/**
 * 每卡一個平面：k 只由 box 算一次；box／image／label／star 為平面內矩形（公尺）。
 * x 向右、y 向上；w／h／位移皆 ×k（等比）。
 */
export function cardPlane(card, sizeDistM) {
    const box = card.box;
    const az0 = ((box.azMin + box.azMax) / 2) * Math.PI / 180;
    const el0 = ((box.elMin + box.elMax) / 2) * Math.PI / 180;
    const dEl = (box.elMax - box.elMin) * Math.PI / 180;
    const placeDistM = card.distM ?? sizeDistM;
    const horiz = Math.cos(el0) * placeDistM;
    const k = Math.max(1 - Math.tan(dEl / 2) * Math.abs(Math.sin(el0)), 0.5);
    const pose = {
        position: {
            x: -Math.sin(az0) * horiz,
            y: Math.sin(el0) * placeDistM,
            z: -Math.cos(az0) * horiz,
        },
        rotation: { x: el0, y: az0, z: 0 },
        order: 'YXZ',
    };
    function piece(rect) {
        if (!rect) return null;
        const caz = ((rect.azMin + rect.azMax) / 2) * Math.PI / 180;
        const cel = ((rect.elMin + rect.elMax) / 2) * Math.PI / 180;
        const wAz = (rect.azMax - rect.azMin) * Math.PI / 180;
        const hEl = (rect.elMax - rect.elMin) * Math.PI / 180;
        return {
            x: sizeDistM * Math.tan(az0 - caz) * k,
            y: sizeDistM * Math.tan(cel - el0) * k,
            w: 2 * sizeDistM * Math.tan(wAz / 2) * k,
            h: 2 * sizeDistM * Math.tan(hEl / 2) * k,
        };
    }
    const image = piece(card.image);
    const label = piece(card.label);
    const boxR = piece(box);
    let star = null;
    if (image) {
        const insetM = sizeDistM * Math.tan(0.4 * Math.PI / 180) * k;
        const starM = 2 * sizeDistM * Math.tan(1.2 * Math.PI / 180) * k;
        star = {
            x: image.x + image.w / 2 - insetM - starM / 2,
            y: image.y + image.h / 2 - insetM - starM / 2,
            w: starM,
            h: starM,
        };
    }
    return { pose, k, box: boxR, image, label, star };
}

/** 圖片等比縮進槽（contain、置中）；無效比例 → {1,1}。 */
export function containScale(imgAspect, slotAspect) {
    if (!(Number.isFinite(imgAspect) && imgAspect > 0
        && Number.isFinite(slotAspect) && slotAspect > 0)) {
        return { x: 1, y: 1 };
    }
    if (imgAspect > slotAspect) return { x: 1, y: slotAspect / imgAspect };
    return { x: imgAspect / slotAspect, y: 1 };
}

export function wallPose(anchor) {
    return {
        position: { x: anchor.head.x, y: anchor.head.y, z: anchor.head.z },
        rotation: { x: anchor.pitch, y: anchor.yaw, z: 0 },
        order: 'YXZ',
    };
}

/**
 * 彎曲底板：同一圓柱面（水平半徑 distM+behindM），方位／仰角相對 board 外擴。
 * 三角形繞序使法線朝頭（圓柱軸心）；材質建議 DoubleSide。
 */
export function boardGridGeometry(board, distM, {
    expandDeg = 0.8, segX = 16, segY = 4, behindM = 0.02,
} = {}) {
    const R = distM + behindM;
    const azLo = board.azMin - expandDeg, azHi = board.azMax + expandDeg;
    const elLo = board.elMin - expandDeg, elHi = board.elMax + expandDeg;
    const nx = segX + 1, ny = segY + 1;
    const positions = new Float32Array(nx * ny * 3);
    for (let j = 0; j <= segY; j++) {
        const el = (elLo + (elHi - elLo) * (j / segY)) * Math.PI / 180;
        const y = R * Math.tan(el);
        for (let i = 0; i <= segX; i++) {
            const az = (azLo + (azHi - azLo) * (i / segX)) * Math.PI / 180;
            const p = (j * nx + i) * 3;
            positions[p] = -Math.sin(az) * R;
            positions[p + 1] = y;
            positions[p + 2] = -Math.cos(az) * R;
        }
    }
    const indices = new Uint16Array(segX * segY * 6);
    let t = 0;
    for (let j = 0; j < segY; j++) {
        for (let i = 0; i < segX; i++) {
            const a = j * nx + i, b = a + 1, c = a + nx, d = c + 1;
            // 法線朝頭：先走仰角再走方位
            indices[t++] = a; indices[t++] = c; indices[t++] = b;
            indices[t++] = b; indices[t++] = c; indices[t++] = d;
        }
    }
    return { positions, indices };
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
