// TASK-224a-T4：托盤版面（純函式；繪製／命中接線在後續卡）。

export const TRAY_CANVAS = { w: 1920, h: 528 };
export const TRAY_WIDTH_M = 1.3;
export const TRAY_DIST_M = 1.0;
export const HIT_MIN_DEG = 4;
export const BTN_W = 128;
const BTN_H = 160;
const BTN_GAP = 12;
const SEP_W = 33;
const PAD = 40;
const ROW1_Y = 40;
const ROW1_H = 136;
const TIME_W = 200;
const BAR_X = 264;
const BAR_W = 1392;
const MARK_W = 112;
const MARK_RING_W = 48;
const MARK_TEXT_HALF = 56;
const ROW2_Y = 200;
const RULE_Y = 384;
const ROW3_Y = 400;
const ROW3_H = 88;
const NUMBER_W = 320;
const NUMBER_X = 1560;
const RIGHT_EDGE = 1880;
const CONTENT_W = TRAY_CANVAS.w - PAD * 2;
const MIN_CAP_FONT = 18;
const MAX_CAP_FONT = 30;
const MIN_HELP_FONT = 22;
const MAX_HELP_FONT = 34;

function clamp(n, lo, hi) {
    return Math.min(hi, Math.max(lo, n));
}

function fitFont(text, maxW, start, min, measureText) {
    let fp = start;
    while (fp > min && measureText(text, fp) > maxW) fp -= 1;
    return { fontPx: fp, overflow: measureText(text, fp) > maxW };
}

function groupWidth(n, btnW) {
    if (n <= 0) return 0;
    return n * btnW + (n - 1) * BTN_GAP;
}

function placeGroup(buttons, ids, group, x, y, btnW, meta) {
    let cx = x;
    for (const id of ids) {
        const m = meta(id) || {};
        const btn = {
            id, group, icon: m.icon ?? null, x: cx, y, w: btnW, h: BTN_H,
        };
        if (m.alt != null) btn.alt = m.alt;
        if (m.label != null) btn.label = m.label;
        if (m.cap != null) {
            btn.cap = m.cap;
            const fit = fitFont(m.cap, btnW - 16, MAX_CAP_FONT, MIN_CAP_FONT, m.measureText);
            btn.capFontPx = fit.fontPx;
            if (fit.overflow) btn.overflow = true;
            else btn.overflow = false;
        }
        buttons.push(btn);
        cx += btnW + BTN_GAP;
    }
    return groupWidth(ids.length, btnW);
}

/**
 * @param {{
 *   vr:boolean, partCount:number, markFrac?:number|null, input?:string,
 *   rightGroup?:string[], labels:Record<string,string>,
 *   measureText:(text:string,fontPx:number)=>number
 * }} opts
 */
export function layoutTray({
    vr, partCount, markFrac = null, input = 'pad', rightGroup = ['exit'],
    labels, measureText,
}) {
    void input;
    const buttons = [];
    const dividers = [];

    const playIds = ['back10', 'play', 'fwd10'];
    const partIds = partCount > 1
        ? Array.from({ length: partCount }, (_, i) => `part:${i}`)
        : [];
    const screenIds = vr ? ['center', 'swap', 'proj180'] : ['center', 'curve', 'proj180'];
    const rightIds = (rightGroup || []).filter((id) => id === 'exit');

    const playW = groupWidth(playIds.length, BTN_W);
    const screenW = groupWidth(screenIds.length, BTN_W);
    const rightW = groupWidth(rightIds.length, BTN_W);
    const groups = 1 + (partIds.length ? 1 : 0) + 1 + (rightIds.length ? 1 : 0);
    const sepTotal = (groups - 1) * SEP_W;
    const partAvail = CONTENT_W - playW - screenW - rightW - sepTotal;
    const partBtnW = partIds.length
        ? Math.min(BTN_W, Math.floor((partAvail - (partIds.length - 1) * BTN_GAP) / partIds.length))
        : BTN_W;
    const partW = groupWidth(partIds.length, partBtnW);

    const btnMeta = (id) => {
        if (id === 'back10') return { icon: 'back10' };
        if (id === 'play') return { icon: 'play', alt: 'pause' };
        if (id === 'fwd10') return { icon: 'fwd10' };
        if (id.startsWith('part:')) {
            const n = Number(id.slice(5));
            return { icon: null, label: String(n + 1) };
        }
        if (id === 'center') return { icon: 'center', cap: labels.center, measureText };
        if (id === 'swap') return { icon: 'swap', cap: labels.swap, measureText };
        if (id === 'curve') return { icon: 'curve', cap: labels.curve, measureText };
        if (id === 'proj180') return { icon: 'dome', cap: labels.proj180, measureText };
        if (id === 'exit') return { icon: 'exit', cap: labels.exit, measureText };
        return {};
    };

    let cx = PAD;
    placeGroup(buttons, playIds, 'play', cx, ROW2_Y, BTN_W, btnMeta);
    cx += playW;

    if (partIds.length) {
        dividers.push({ x: cx + SEP_W / 2, y: ROW2_Y, h: BTN_H });
        cx += SEP_W;
        placeGroup(buttons, partIds, 'part', cx, ROW2_Y, partBtnW, btnMeta);
        cx += partW;
    }

    dividers.push({ x: cx + SEP_W / 2, y: ROW2_Y, h: BTN_H });
    cx += SEP_W;
    placeGroup(buttons, screenIds, 'screen', cx, ROW2_Y, BTN_W, btnMeta);

    if (rightIds.length) {
        const rightX = RIGHT_EDGE - rightW;
        dividers.push({ x: rightX - SEP_W / 2, y: ROW2_Y, h: BTN_H });
        placeGroup(buttons, rightIds, 'right', rightX, ROW2_Y, BTN_W, btnMeta);
    }

    const bar = { id: 'bar', x: BAR_X, y: ROW1_Y, w: BAR_W, h: ROW1_H };
    let mark = null;
    let markRing = null;
    if (markFrac != null) {
        const frac = clamp(markFrac, 0, 1);
        const cx = bar.x + frac * bar.w;
        const ringX = clamp(cx, bar.x + 12, bar.x + bar.w - 12);
        const textX = clamp(cx, bar.x + 70, bar.x + bar.w - 70);
        const trackBottom = ROW1_Y + ROW1_H / 2 + 11;
        mark = { id: 'mark', x: textX - MARK_TEXT_HALF, y: trackBottom, w: MARK_W, h: ROW2_Y - trackBottom };
        markRing = { id: 'markRing', x: ringX - MARK_RING_W / 2, y: bar.y, w: MARK_RING_W, h: bar.h };
    }

    const helpMaxW = NUMBER_X - 24 - PAD;
    const helpFit = fitFont(labels.help || '', helpMaxW, MAX_HELP_FONT, MIN_HELP_FONT, measureText);
    const numFit = fitFont(labels.number || '', NUMBER_W, MAX_HELP_FONT, MIN_HELP_FONT, measureText);

    return {
        size: TRAY_CANVAS,
        buttons,
        bar,
        mark,
        markRing,
        time: {
            left: { x: PAD, y: ROW1_Y, w: TIME_W, h: ROW1_H, align: 'left' },
            right: { x: TRAY_CANVAS.w - PAD - TIME_W, y: ROW1_Y, w: TIME_W, h: ROW1_H, align: 'right' },
        },
        help: {
            x: PAD, y: ROW3_Y, w: helpMaxW, h: ROW3_H,
            fontPx: helpFit.fontPx, text: labels.help || '',
        },
        number: {
            x: NUMBER_X, y: ROW3_Y, w: NUMBER_W, h: ROW3_H,
            fontPx: numFit.fontPx, text: labels.number || '',
        },
        dividers,
        rule: { x: PAD, y: RULE_Y, w: CONTENT_W },
    };
}

function inRect(r, x, y) {
    return x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h;
}

/** @param {*} layout @param {number} x @param {number} y */
export function hitTray(layout, x, y) {
    if ((layout.markRing && inRect(layout.markRing, x, y))
        || (layout.mark && inRect(layout.mark, x, y))) return 'mark';
    for (const b of layout.buttons) {
        if (inRect(b, x, y)) return b.id;
    }
    if (layout.bar && inRect(layout.bar, x, y)) return 'bar';
    return null;
}

/** @param {{size:{w:number,h:number}}} layout @param {{x:number,y:number}} uv */
export function uvToPx(layout, uv) {
    return { x: uv.x * layout.size.w, y: (1 - uv.y) * layout.size.h };
}

/** @param {string} id */
export function parsePartId(id) {
    const m = /^part:(\d+)$/.exec(String(id));
    return m ? Number(m[1]) : null;
}
