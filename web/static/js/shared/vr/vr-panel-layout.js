// TASK-223-T5b：面板按鈕列配置（字級縮放）與命中測試（純邏輯）。
// 標籤字串由呼叫端以 labels 傳入；本檔不碰 i18n。

/**
 * @param {{
 *   vr:boolean, paused:boolean, ended:boolean,
 *   abState:'none'|'a'|'ab', more:boolean, multiPart:boolean,
 *   labels:Record<string,string>
 * }} opts
 */
export function buildRows({ vr, paused, ended, abState, more, multiPart, labels }) {
    const playLabel = ended ? labels.replay : paused ? labels.play : labels.pause;
    const abLabel = abState === 'none' ? labels.ab
        : abState === 'a' ? labels.abSetB
            : labels.abCancel;
    const main = [
        { id: 'seek_m60', label: labels.seekM60, on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'seek_m10', label: labels.seekM10, on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'play', label: playLabel, on: true, widthRatio: 1.1, gapBefore: 0 },
        { id: 'seek_p10', label: labels.seekP10, on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'seek_p60', label: labels.seekP60, on: false, widthRatio: 1, gapBefore: 0 },
        { id: 'ab', label: abLabel, on: abState !== 'none', widthRatio: 1.2, gapBefore: 0 },
        { id: 'more', label: labels.more, on: !!more, widthRatio: 0.9, gapBefore: 0 },
        { id: 'leave', label: labels.leave, on: false, widthRatio: 0.9, gapBefore: 30 },
    ];

    if (!more) return { main, settings: null };

    const settings = [];
    if (multiPart) {
        settings.push(
            { id: 'part_prev', label: labels.partPrev, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'part_next', label: labels.partNext, on: false, widthRatio: 1, gapBefore: 0 },
        );
    }
    if (vr) {
        settings.push(
            { id: 'swap', label: labels.swap, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'tilt_up', label: labels.tiltUp, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'tilt_down', label: labels.tiltDown, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'recenter', label: labels.recenter, on: false, widthRatio: 1, gapBefore: 0 },
        );
    } else {
        settings.push(
            { id: 'curve_flat', label: labels.curveFlat, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'curve_mild', label: labels.curveMild, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'curve_curve', label: labels.curveCurve, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'size_down', label: labels.sizeDown, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'size_up', label: labels.sizeUp, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'dist_in', label: labels.distIn, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'dist_out', label: labels.distOut, on: false, widthRatio: 1, gapBefore: 0 },
            { id: 'recenter', label: labels.recenter, on: false, widthRatio: 1, gapBefore: 0 },
        );
    }
    settings.push(
        { id: 'proj_toggle', label: labels.projToggle, on: false, widthRatio: 1, gapBefore: 0 },
    );
    return { main, settings };
}

/**
 * @param {Array<{id:string,label:string,widthRatio?:number,gapBefore?:number}>} buttons
 * @param {{
 *   x:number,y:number,width:number,height:number,gap:number,
 *   fontPx:number,minFontPx:number,padding:number,
 *   measureText:(label:string,fontPx:number)=>number
 * }} opts
 */
export function layoutRow(buttons, {
    x, y, width, height, gap, fontPx, minFontPx, padding, measureText,
}) {
    const gapBeforeSum = buttons.reduce((s, b) => s + (b.gapBefore || 0), 0);
    const ratioSum = buttons.reduce((s, b) => s + (b.widthRatio || 1), 0);
    const unit = (width - gap * (buttons.length - 1) - gapBeforeSum) / ratioSum;
    let cx = x;
    const rects = [];
    for (const b of buttons) {
        cx += b.gapBefore || 0;
        const w = unit * (b.widthRatio || 1);
        let fp = fontPx;
        const maxW = w - 2 * padding;
        while (fp > minFontPx && measureText(b.label, fp) > maxW) fp -= 1;
        const overflow = measureText(b.label, fp) > maxW;
        rects.push({ id: b.id, x: cx, y, w, h: height, fontPx: fp, overflow });
        cx += w + gap;
    }
    return rects;
}

/** @param {Array<{id:string,x:number,y:number,w:number,h:number}>} rects */
export function hitTest(rects, px, py) {
    for (const r of rects) {
        if (px >= r.x && px <= r.x + r.w && py >= r.y && py <= r.y + r.h) return r.id;
    }
    return null;
}
