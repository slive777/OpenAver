// TASK-224a-T4：托盤圖示資料（自 poc SVG 換算；Path2D 由參數注入）。

const jumpParts = (flipX) => [
    { d: 'M12 4.5a7.5 7.5 0 1 1-7.3 5.8', mode: 'stroke', ...(flipX ? { flipX: true } : {}) },
    { d: 'M14.8 1.9L12 4.5l2.8 2.6', mode: 'stroke', ...(flipX ? { flipX: true } : {}) },
];

const jumpText = { str: '10', x: 12, y: 15.6, size: 8.6, weight: 700 };

function rr(x, y, w, h, r) {
    const s = w - 2 * r;
    const t = h - 2 * r;
    return `M${x + r} ${y}h${s}a${r} ${r} 0 0 1 ${r} ${r}v${t}a${r} ${r} 0 0 1 ${-r} ${r}h${-s}a${r} ${r} 0 0 1 ${-r} ${-r}v${-t}a${r} ${r} 0 0 1 ${r} ${-r}z`;
}

const screenBase = (d) => ([
    { d, mode: 'stroke' },
    { d: 'M3 18.5h18', mode: 'stroke', alpha: 0.35 },
]);

export const ICONS = {
    back10: { box: 24, parts: jumpParts(false), text: jumpText },
    fwd10: { box: 24, parts: jumpParts(true), text: jumpText },
    play: {
        box: 24,
        parts: [{
            d: 'M7.5 4.9v14.2a.8.8 0 0 0 1.2.7l11.6-7.1a.8.8 0 0 0 0-1.4L8.7 4.2a.8.8 0 0 0-1.2.7z',
            mode: 'fill',
        }],
    },
    pause: {
        box: 24,
        parts: [
            { d: rr(6, 4.5, 4.2, 15, 1.3), mode: 'fill' },
            { d: rr(13.8, 4.5, 4.2, 15, 1.3), mode: 'fill' },
        ],
    },
    center: {
        box: 24,
        parts: [
            { d: 'M18.5 12a6.5 6.5 0 1 1-13 0a6.5 6.5 0 1 1 13 0', mode: 'stroke' },
            { d: 'M12 2.5v5M12 16.5v5M2.5 12h5M16.5 12h5', mode: 'stroke' },
            { d: 'M13.4 12a1.4 1.4 0 1 1-2.8 0a1.4 1.4 0 1 1 2.8 0', mode: 'fill' },
        ],
    },
    swap: {
        box: 24,
        parts: [
            { d: 'M7 4L3 8l4 4', mode: 'stroke' },
            { d: 'M3 8h15', mode: 'stroke' },
            { d: 'M17 12l4 4-4 4', mode: 'stroke' },
            { d: 'M21 16H6', mode: 'stroke' },
        ],
    },
    dome: {
        box: 24,
        parts: [
            { d: 'M3 17a9 9 0 0 1 18 0', mode: 'stroke' },
            { d: 'M2 17h20', mode: 'stroke' },
            { d: 'M12 8v9', mode: 'stroke' },
        ],
    },
    flat: { box: 24, parts: screenBase('M3 10h18') },
    mild: { box: 24, parts: screenBase('M3 8.5q9 4.5 18 0') },
    curve: { box: 24, parts: screenBase('M3 6.5q9 10 18 0') },
    exit: {
        box: 24,
        parts: [
            { d: 'M5.5 5.5l13 13', mode: 'stroke' },
            { d: 'M18.5 5.5l-13 13', mode: 'stroke' },
        ],
    },
    // star 輪廓／實心同源 POC STAR（box 16）；stills 自繪相框＋山形。
    star: {
        box: 16,
        parts: [{
            d: 'M3.612 15.443c-.386.198-.824-.149-.746-.592l.83-4.73L.173 6.765c-.329-.314-.158-.888.283-.95l4.898-.696L7.538.792c.197-.39.73-.39.927 0l2.184 4.327 4.898.696c.441.062.612.636.282.95l-3.522 3.356.83 4.73c.078.443-.36.79-.746.592L8 13.187l-4.389 2.256z',
            mode: 'stroke',
        }],
    },
    'star-fill': {
        box: 16,
        parts: [{
            d: 'M3.612 15.443c-.386.198-.824-.149-.746-.592l.83-4.73L.173 6.765c-.329-.314-.158-.888.283-.95l4.898-.696L7.538.792c.197-.39.73-.39.927 0l2.184 4.327 4.898.696c.441.062.612.636.282.95l-3.522 3.356.83 4.73c.078.443-.36.79-.746.592L8 13.187l-4.389 2.256z',
            mode: 'fill',
        }],
    },
    stills: {
        box: 24,
        parts: [
            { d: rr(3, 5, 18, 14, 2), mode: 'stroke' },
            { d: 'M6 15l4-5 3 3 3-4 4 6H6z', mode: 'fill' },
            { d: 'M16.5 8.5a1.5 1.5 0 1 1-3 0a1.5 1.5 0 1 1 3 0', mode: 'fill' },
        ],
    },
    similar: {
        box: 24,
        parts: [
            { d: rr(3.5, 4, 7, 7, 1.6), mode: 'stroke' },
            { d: rr(13.5, 4, 7, 7, 1.6), mode: 'stroke' },
            { d: rr(3.5, 13.5, 7, 7, 1.6), mode: 'stroke' },
            { d: rr(13.5, 13.5, 7, 7, 1.6), mode: 'stroke' },
        ],
    },
};

/**
 * @param {*} ctx @param {typeof Path2D} Path2DCtor @param {string} id
 * @param {{x:number,y:number,size:number,color:string}} opts
 */
export function drawIcon(ctx, Path2DCtor, id, { x, y, size, color }) {
    const icon = ICONS[id];
    if (!icon) return;
    const s = size / icon.box;
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(s, s);
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 1.8;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    for (const p of icon.parts) {
        ctx.save();
        if (p.flipX) {
            ctx.translate(icon.box, 0);
            ctx.scale(-1, 1);
        }
        if (p.alpha != null) ctx.globalAlpha *= p.alpha;
        const path = new Path2DCtor(p.d);
        if (p.mode === 'fill') ctx.fill(path);
        else ctx.stroke(path);
        ctx.restore();
    }
    if (icon.text) {
        const t = icon.text;
        ctx.font = `${t.weight} ${t.size}px sans-serif`;
        ctx.textAlign = 'center';
        ctx.textBaseline = 'alphabetic';
        ctx.fillText(t.str, t.x, t.y);
    }
    ctx.restore();
}
