// 托盤版面（純函式；繪製／命中接線在 tray／pointer）。

export const TRAY_CANVAS = { w: 1088, h: 320 };
export const TRAY_WIDTH_M = 1.0;
export const TRAY_DIST_M = 1.0;
export const HIT_MIN_DEG = 3.5;
const BTN_W = 80;
const BTN_H = 100;
const BTN_GAP = 8;
const SEP_W = 24;
const PAD = 36;
const ROW1_Y = 18;
const ROW1_H = 84;
const TIME_W = 104;
const BAR_X = 152;
const BAR_W = 784;
const MARK_W = 68;
const MARK_RING_W = 56;
const MARK_TEXT_HALF = 34;
const ROW2_Y = 112;
const RULE_Y = 224;
const ROW3_Y = 232;
const ROW3_H = 72;
const NUMBER_W = 170;
const NUMBER_X = 882;
const CAP_FONT = 20;
const HELP_FONT = 18;
const MIN_PART_LABEL_FONT = 12;
const MAX_PART_LABEL_FONT = 32;
const MIN_PART_GAP = 4;
const RING_INSET = MARK_RING_W / 2;
const TEXT_INSET = MARK_TEXT_HALF;
const TRACK_BELOW = 6;

function clamp(n, lo, hi) {
    return Math.min(hi, Math.max(lo, n));
}

function fitFont(text, maxW, start, min, measureText) {
    let fp = start;
    while (fp > min && measureText(text, fp) > maxW) fp -= 1;
    return { fontPx: fp, overflow: measureText(text, fp) > maxW };
}

function groupWidth(n, btnW, gap = BTN_GAP) {
    if (n <= 0) return 0;
    return n * btnW + (n - 1) * gap;
}

function placeGroup(buttons, ids, group, x, y, btnW, meta, gap = BTN_GAP) {
    let cx = x;
    for (const id of ids) {
        const m = meta(id) || {};
        const btn = {
            id, group, icon: m.icon ?? null, x: cx, y, w: btnW, h: BTN_H,
        };
        if (m.label != null) {
            btn.label = m.label;
            // 鈕縮窄後數字字級跟著縮，下限 12（量「12」寬後定）
            if (m.measureText) {
                const fit = fitFont(m.label, btnW - 16, MAX_PART_LABEL_FONT, MIN_PART_LABEL_FONT, m.measureText);
                btn.labelFontPx = fit.fontPx;
            }
        }
        if (m.cap != null) {
            btn.cap = m.cap;
            const fit = fitFont(m.cap, btnW - 16, CAP_FONT, CAP_FONT, m.measureText);
            btn.capFontPx = fit.fontPx;
            if (fit.overflow) btn.overflow = true;
            else btn.overflow = false;
        }
        buttons.push(btn);
        cx += btnW + gap;
    }
    return groupWidth(ids.length, btnW, gap);
}
/**
 * @param {{
 *   vr:boolean, partCount:number, markFrac?:number|null,
 *   rightGroup?:string[], labels:Record<string,string>,
 *   features?:{star?:boolean,stills?:boolean,similar?:boolean,cc?:boolean},
 *   measureText:(text:string,fontPx:number)=>number
 * }} opts
 */
export function layoutTray({
    vr, partCount, markFrac = null, rightGroup = ['exit'],
    labels, measureText, features = { star: false, stills: false, similar: false, cc: false },
}) {
    const buttons = [];
    const dividers = [];

    const partIds = partCount > 1
        ? Array.from({ length: partCount }, (_, i) => `part:${i}`)
        : [];
    const screenIds = vr ? ['center', 'swap', 'proj180', 'zoom'] : ['center', 'curve', 'proj180', 'zoom'];
    const featureIds = ['star', 'stills', 'similar', 'cc'].filter((id) => features?.[id]);
    const rightIds = (rightGroup || []).filter((id) => id === 'exit');

    // 先縮分隔／邊到下限；仍放不下再等寬縮數字鈕（≤4 段仍 80）。
    let sepW = SEP_W;
    let pad = PAD;
    let partBtnW = BTN_W;
    let otherBtnW = BTN_W;
    let partGap = BTN_GAP;
    let rightEdge = TRAY_CANVAS.w - pad;
    const widths = () => {
        const screenW = groupWidth(screenIds.length, otherBtnW);
        const featureW = groupWidth(featureIds.length, otherBtnW);
        const rightW = groupWidth(rightIds.length, otherBtnW);
        const partW = groupWidth(partIds.length, partBtnW, partGap);
        const nSep = [partIds, screenIds, featureIds, rightIds]
            .filter((g) => g.length > 0).length - 1;
        return {
            screenW, featureW, rightW, partW,
            sepTotal: Math.max(0, nSep) * sepW,
            content: TRAY_CANVAS.w - pad * 2,
        };
    };
    let w = widths();
    let used = w.partW + w.screenW + w.featureW + w.rightW + w.sepTotal;
    while (used > w.content && (sepW > 8 || pad > 16)) {
        if (sepW > 8) sepW -= 1;
        else pad -= 1;
        rightEdge = TRAY_CANVAS.w - pad;
        w = widths();
        used = w.partW + w.screenW + w.featureW + w.rightW + w.sepTotal;
    }
    if (used > w.content) {
        const groups = [partIds, screenIds, featureIds, rightIds].filter((g) => g.length > 0);
        const totalBtns = groups.reduce((sum, g) => sum + g.length, 0);
        const gapsTotal = groups.reduce((sum, g) => sum + (g.length - 1) * BTN_GAP, 0);
        const otherW = clamp(Math.floor((w.content - w.sepTotal - gapsTotal) / totalBtns), 67, BTN_W);
        otherBtnW = otherW;
        if (partIds.length) partBtnW = otherW;
        w = widths();
    }
    if (partIds.length) {
        const fixed = w.screenW + w.featureW + w.rightW + w.sepTotal;
        const partAvail = w.content - fixed;
        // partBtnW = min(partBtnW, floor((avail − (n−1)×gap) / n))
        partBtnW = Math.min(
            partBtnW,
            Math.floor((partAvail - (partIds.length - 1) * partGap) / partIds.length),
        );
        if (partBtnW < otherBtnW && partGap > MIN_PART_GAP) {
            partGap = MIN_PART_GAP;
            partBtnW = Math.min(
                otherBtnW,
                Math.floor((partAvail - (partIds.length - 1) * partGap) / partIds.length),
            );
        }
        partBtnW = Math.max(1, partBtnW);
        w = widths();
    }

    const btnMeta = (id) => {
        if (id.startsWith('part:')) {
            const n = Number(id.slice(5));
            return { icon: null, label: String(n + 1), measureText };
        }
        if (id === 'center') return { icon: 'center', cap: labels.center, measureText };
        if (id === 'swap') return { icon: 'swap', cap: labels.swap, measureText };
        if (id === 'curve') return { icon: 'curve', cap: labels.curve, measureText };
        if (id === 'proj180') return { icon: 'dome', cap: labels.proj180, measureText };
        if (id === 'zoom') return { label: labels.zoom || '100%', cap: labels.zoomCap, measureText };
        if (id === 'exit') return { icon: 'exit', cap: labels.exit, measureText };
        if (id === 'star') return { icon: 'star', cap: labels.star, measureText };
        if (id === 'stills') return { icon: 'stills', cap: labels.stills, measureText };
        if (id === 'similar') return { icon: 'similar', cap: labels.similar, measureText };
        if (id === 'cc') return { icon: 'cc', cap: labels.cc, measureText };
        return {};
    };

    let cx = pad;
    const pushSep = () => {
        dividers.push({ x: cx + sepW / 2, y: ROW2_Y, h: BTN_H });
        cx += sepW;
    };

    if (partIds.length) {
        if (buttons.length) pushSep();
        placeGroup(buttons, partIds, 'part', cx, ROW2_Y, partBtnW, btnMeta, partGap);
        cx += w.partW;
    }
    if (screenIds.length) {
        if (buttons.length) pushSep();
        placeGroup(buttons, screenIds, 'screen', cx, ROW2_Y, otherBtnW, btnMeta);
        cx += w.screenW;
    }
    if (featureIds.length) {
        if (buttons.length) pushSep();
        placeGroup(buttons, featureIds, 'feature', cx, ROW2_Y, otherBtnW, btnMeta);
        cx += w.featureW;
    }
    if (rightIds.length) {
        const rightX = rightEdge - w.rightW;
        dividers.push({ x: rightX - sepW / 2, y: ROW2_Y, h: BTN_H });
        placeGroup(buttons, rightIds, 'right', rightX, ROW2_Y, otherBtnW, btnMeta);
    }
    const bar = { id: 'bar', x: BAR_X, y: ROW1_Y, w: BAR_W, h: ROW1_H };
    let mark = null;
    let markRing = null;
    if (markFrac != null) {
        const frac = clamp(markFrac, 0, 1);
        const mx = bar.x + frac * bar.w;
        const ringX = clamp(mx, bar.x + RING_INSET, bar.x + bar.w - RING_INSET);
        const textX = clamp(mx, bar.x + TEXT_INSET, bar.x + bar.w - TEXT_INSET);
        const trackBottom = ROW1_Y + ROW1_H / 2 + TRACK_BELOW;
        mark = { id: 'mark', x: textX - MARK_TEXT_HALF, y: trackBottom, w: MARK_W, h: ROW2_Y - trackBottom };
        markRing = { id: 'markRing', x: ringX - MARK_RING_W / 2, y: bar.y, w: MARK_RING_W, h: bar.h };
    }

    const helpMaxW = NUMBER_X - pad;
    const helpFit = fitFont(labels.help || '', helpMaxW, HELP_FONT, HELP_FONT, measureText);
    const numFit = fitFont(labels.number || '', NUMBER_W, HELP_FONT, HELP_FONT, measureText);

    return {
        size: TRAY_CANVAS,
        buttons,
        bar,
        mark,
        markRing,
        time: {
            left: { x: pad, y: ROW1_Y, w: TIME_W, h: ROW1_H, align: 'left' },
            right: { x: TRAY_CANVAS.w - pad - TIME_W, y: ROW1_Y, w: TIME_W, h: ROW1_H, align: 'right' },
        },
        help: {
            x: pad, y: ROW3_Y, w: helpMaxW, h: ROW3_H,
            fontPx: helpFit.fontPx, text: labels.help || '',
        },
        number: {
            x: NUMBER_X, y: ROW3_Y, w: NUMBER_W, h: ROW3_H,
            fontPx: numFit.fontPx, text: labels.number || '',
        },
        dividers,
        rule: { x: pad, y: RULE_Y, w: TRAY_CANVAS.w - pad * 2 },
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
