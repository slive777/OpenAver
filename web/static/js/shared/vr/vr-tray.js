// TASK-224a-T5 tray rendering and state.
import { layoutTray, hitTray, uvToPx, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { drawIcon } from './vr-icons.js';
import { formatClock, formatSigned } from './vr-format.js';
export const TRAY_AUTOHIDE_MS = 4000;
export const ENTRY_SHOW_MS = 4000;
export const DRAG_REDRAW_MS = 33;
export const TRAY_FILL_ALPHA = 0.88;
export const TRAY_COLORS = {
    fill: 'rgba(11, 16, 22, 0.88)', // --tray-fill
    border: 'rgba(255, 255, 255, 0.15)', // --tray-border
    ink: 'rgba(255, 255, 255, 0.92)', // --ink
    ink2: 'rgba(255, 255, 255, 0.66)', // --ink-2
    ink3: 'rgba(255, 255, 255, 0.42)', // --ink-3
    hairline: 'rgba(255, 255, 255, 0.10)', // --hairline
    hover: 'rgba(255, 255, 255, 0.10)', // --hover
    press: 'rgba(255, 255, 255, 0.18)', // --press
    on: 'rgba(255, 255, 255, 0.15)', // --on
    track: 'rgba(255, 255, 255, 0.16)', // --track
    bubble: 'rgba(5, 7, 13, 0.94)', // .peek
};
// 深色 --pick-gold-star oklch(0.88 0.14 78) → sRGB（L/C/H→OKLab→線性 RGB→gamma）
export const PICK_GOLD_STAR = '#ffcb63';
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const dot = (a, b) => a.x * b.x + a.y * b.y + a.z * b.z;
const sub = (a, b) => ({ x: a.x - b.x, y: a.y - b.y, z: a.z - b.z });
const cross = (a, b) => ({ x: a.y * b.z - a.z * b.y, y: a.z * b.x - a.x * b.z, z: a.x * b.y - a.y * b.x });
export function createTray({ ctx, Path2D, t, measureText, scale = 1 }) {
    const measure = measureText || ((value, px) => { ctx.font = `${px}px sans-serif`; return ctx.measureText(value).width; });
    const iconCtx = new Proxy(ctx, {
        get(target, key) {
            if (key === 'fillText') return (value, x, y) => target.fillText(value, x, y, 24);
            const value = target[key];
            return typeof value === 'function' ? value.bind(target) : value;
        },
        set(target, key, value) { target[key] = value; return true; },
    });
    let L = null, shown = false, entered = false, idleSince = null, deadline = 0;
    let lastTime = -Infinity, signature = null;
    function rect(x, y, w, h, r, color) {
        ctx.fillStyle = color; ctx.beginPath(); ctx.roundRect(x, y, w, h, r); ctx.fill();
    }
    function text(value, x, y, size, color, align, maxWidth) {
        ctx.fillStyle = color; ctx.font = `${size}px sans-serif`; ctx.textAlign = align;
        ctx.textBaseline = 'middle'; ctx.fillText(value, x, y, maxWidth);
    }
    function helpGroups(vr) {
        const seek = [t('showcase.vr_player.help_key_seek'), t('showcase.vr_player.help_seek')];
        const zoom = [t('showcase.vr_player.help_key_zoom'), t('showcase.vr_player.help_zoom')];
        const zoomVr = [t('showcase.vr_player.help_key_zoom'), t('showcase.vr_player.help_zoom_vr')];
        const trigger = [t('showcase.vr_player.help_key_trigger'), t('showcase.vr_player.help_pause')];
        const drag = [t('showcase.vr_player.help_key_drag'), vr ? t('showcase.vr_player.help_drag_vr') : t('showcase.vr_player.help_drag_flat')];
        const tray = [t('showcase.vr_player.help_key_tray'), t('showcase.vr_player.help_tray')];
        const exit = [t('showcase.vr_player.help_key_exit'), t('showcase.vr_player.help_exit')];
        return vr ? [seek, zoomVr, trigger, drag, tray, exit] : [seek, zoom, trigger, drag, tray, exit];
    }
    function drawHelp(groups) {
        // 字級固定；放不下就從最左組起丟按鍵框，不縮到 18 以下、不默默截尾。
        const h = L.help, font = h.fontPx;
        const keyWidth = (key, px) => Array.from(key).reduce((sum, ch) => sum + ('◀▶▲▼'.includes(ch) ? px * 0.8 : measure(ch, px)), 0);
        const pad = font * 0.5, gap = font * 0.3;
        const groupW = (key, label, boxed) => {
            const labelW = measure(label, font);
            if (boxed) return keyWidth(key, font) + pad * 2 + gap + labelW + font * 0.5;
            return keyWidth(key, font) + gap + labelW + font * 0.5;
        };
        const drawKeyChars = (key, startX, midY) => {
            let kx = startX;
            for (const ch of key) {
                const cw = keyWidth(ch, font);
                if ('◀▶▲▼'.includes(ch)) {
                    const cx = kx + cw / 2, r = font * 0.3;
                    const points = ch === '◀' ? [[-1, 0], [1, -1], [1, 1]] : ch === '▶' ? [[1, 0], [-1, -1], [-1, 1]] : ch === '▲' ? [[0, -1], [-1, 1], [1, 1]] : [[0, 1], [-1, -1], [1, -1]];
                    ctx.fillStyle = TRAY_COLORS.ink2; ctx.beginPath();
                    ctx.moveTo(cx + points[0][0] * r, midY + points[0][1] * r);
                    for (const p of points.slice(1)) ctx.lineTo(cx + p[0] * r, midY + p[1] * r);
                    ctx.closePath(); ctx.fill();
                } else text(ch, kx, midY, font, TRAY_COLORS.ink2, 'left', cw);
                kx += cw;
            }
            return kx;
        };
        let drop = 0;
        const total = () => groups.reduce((sum, [key, label], i) => sum + groupW(key, label, i >= drop), 0);
        while (drop < groups.length && total() > h.w) drop += 1;
        let x = h.x;
        for (let i = 0; i < groups.length; i++) {
            const [key, label] = groups[i];
            const boxed = i >= drop;
            const labelW = measure(label, font);
            const mid = h.y + h.h / 2;
            if (boxed) {
                const kw = keyWidth(key, font) + pad * 2;
                ctx.strokeStyle = 'rgba(255, 255, 255, 0.22)'; ctx.lineWidth = 1.5; ctx.beginPath();
                ctx.roundRect(x, h.y + (h.h - font * 1.45) / 2, kw, font * 1.45, font * 0.25); ctx.stroke();
                drawKeyChars(key, x + pad, mid);
                x += kw + gap;
            } else {
                x = drawKeyChars(key, x, mid) + gap;
            }
            text(label, x, mid, font, TRAY_COLORS.ink3, 'left', labelW);
            x += labelW + font * 0.5;
        }
    }
    function paint(s, groups, target, fraction) {
        const C = TRAY_COLORS, bar = L.bar, cy = bar.y + bar.h / 2;
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        ctx.clearRect(0, 0, L.size.w, L.size.h);
        rect(0, 0, L.size.w, L.size.h, 20, C.fill);
        ctx.strokeStyle = C.border; ctx.lineWidth = 2; ctx.beginPath();
        ctx.roundRect(1, 1, L.size.w - 2, L.size.h - 2, 20); ctx.stroke();
        const thick = s.hover === 'bar' || s.scrub ? 12 : 9;
        rect(bar.x, cy - thick / 2, bar.w, thick, thick / 2, C.track);
        if (fraction > 0) rect(bar.x, cy - thick / 2, fraction * bar.w, thick, thick / 2, C.ink);
        ctx.fillStyle = C.ink; ctx.beginPath(); ctx.arc(bar.x + fraction * bar.w, cy, 10, 0, Math.PI * 2); ctx.fill();
        text(formatClock(target), L.time.left.x, cy, 24, C.ink, 'left', L.time.left.w);
        text(formatClock(s.duration), L.time.right.x + L.time.right.w, cy, 24, C.ink2, 'right', L.time.right.w);
        if (s.scrub && Number.isFinite(s.duration) && s.duration > 0) {
            const x = bar.x + clamp(s.scrub.from / s.duration, 0, 1) * bar.w;
            rect(x - 3, cy - 10, 6, 20, 3, C.ink);
            rect(x - 1, cy - 8, 2, 17, 1, C.bubble);
        }
        if (L.mark) {
            const ringX = L.markRing.x + L.markRing.w / 2;
            const textX = L.mark.x + L.mark.w / 2;
            ctx.fillStyle = C.bubble; ctx.strokeStyle = s.hover === 'mark' || s.pressed === 'mark' ? '#fff' : C.ink;
            ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(ringX, cy, 8, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
            text(t('showcase.vr_player.mark'), textX, cy + 20, 18,
                s.hover === 'mark' || s.pressed === 'mark' ? C.ink : C.ink2, 'center', 79);
        }
        if (s.scrub || (s.hover === 'bar' && s.hoverFrac != null)) {
            const f = clamp(s.scrub ? s.scrub.frac : s.hoverFrac, 0, 1);
            const value = f * (Number.isFinite(s.duration) && s.duration > 0 ? s.duration : 0);
            const label = s.scrub ? `${formatClock(value)}　${formatSigned(value - s.scrub.from)}` : formatClock(value);
            const w = Math.min(bar.w, measure(label, 22) + 16);
            const x = clamp(bar.x + f * bar.w - w / 2, 0, L.size.w - w);
            // 氣泡高約 30 包住 22 字級；頂 ≥4、底 < 軌道把手／scrub 標記上緣（cy−10）
            rect(x, 4, w, 30, 9, C.bubble); text(label, x + w / 2, 19, 22, C.ink, 'center', w - 8);
        }
        for (const b of L.buttons) {
            const on = (b.id === 'swap' && s.swap) || (b.id === 'proj180' && s.vr)
                || b.id === `part:${s.partIndex}` || (s.wallOpen != null && b.id === s.wallOpen);
            const bg = s.pressed === b.id ? C.press : s.hover === b.id ? C.hover : on ? C.on : null;
            if (bg) rect(b.x, b.y, b.w, b.h, 12, bg);
            if (on) rect(b.x + b.w * 0.32, b.y + b.h - 5, b.w * 0.36, 3, 1, C.ink);
            const starFilled = b.id === 'star' && s.pickFilled;
            const color = starFilled ? PICK_GOLD_STAR
                : on || s.hover === b.id || s.pressed === b.id || b.id === 'play' ? C.ink : C.ink2;
            if (b.label) text(b.label, b.x + b.w / 2, b.y + b.h / 2, b.labelFontPx ?? 32, color, 'center', b.w - 16);
            else {
                const icon = b.id === 'play' ? (s.paused || s.ended ? 'play' : 'pause')
                    : starFilled ? 'star-fill'
                    : b.id === 'curve' ? ['flat', 'mild', 'curve'][s.curve] : b.icon;
                const size = b.id === 'play' ? 41 : b.id === 'back10' || b.id === 'fwd10' ? 36 : 31;
                drawIcon(iconCtx, Path2D, icon, { x: b.x + (b.w - size) / 2, y: b.y + (b.cap ? 14 : (b.h - size) / 2), size, color });
                if (b.cap) text(b.cap, b.x + b.w / 2, b.y + 63, b.capFontPx, color, 'center', b.w - 16);
            }
        }
        ctx.strokeStyle = C.hairline; ctx.lineWidth = 2;
        for (const d of L.dividers) { ctx.beginPath(); ctx.moveTo(d.x, d.y + 25); ctx.lineTo(d.x, d.y + d.h - 25); ctx.stroke(); }
        ctx.beginPath(); ctx.moveTo(L.rule.x, L.rule.y); ctx.lineTo(L.rule.x + L.rule.w, L.rule.y); ctx.stroke();
        drawHelp(groups);
        const numberLabel = s.notice || L.number.text;
        if (s.diagBadge) {
            const n = L.number;
            if (numberLabel) text(numberLabel, n.x + n.w, n.y + n.h * 0.36, 18, C.ink3, 'right', n.w);
            text(s.diagBadge, n.x + n.w, n.y + n.h * 0.76, 18, C.ink3, 'right', n.w);
        } else if (numberLabel) {
            text(numberLabel, L.number.x + L.number.w, L.number.y + L.number.h / 2, L.number.fontPx, C.ink2, 'right', L.number.w);
        }
    }
    function draw(s, now) {
        if (!shown) return false;
        const sig = JSON.stringify({ ...s, current: Math.floor(s.current) });
        if ((s.scrub || (s.hover === 'bar' && s.hoverFrac != null)) && now - lastTime < DRAG_REDRAW_MS) return false;
        if (sig === signature) return false;
        const groups = helpGroups(s.vr);
        const duration = Number.isFinite(s.duration) && s.duration > 0 ? s.duration : 0;
        const target = s.scrub ? clamp(s.scrub.frac, 0, 1) * duration : s.seekTarget != null ? s.seekTarget : s.current;
        const fraction = duration ? clamp(target / duration, 0, 1) : 0;
        const curve = [t('showcase.vr_player.curve_flat'), t('showcase.vr_player.curve_mild'), t('showcase.vr_player.curve_curve')][s.curve];
        L = layoutTray({ vr: s.vr, partCount: s.partCount, markFrac: duration && s.mark != null ? s.mark / duration : null,
            features: s.features,
            labels: { center: t('showcase.vr_player.recenter'), swap: t('showcase.vr_player.swap'), curve,
                proj180: t('showcase.vr_player.proj_180'), exit: t('showcase.vr_player.leave'),
                star: t('showcase.vr_player.star'), stills: t('showcase.vr_player.stills'),
                similar: t('showcase.vr_player.similar'),
                help: groups.map((g) => g.join(' ')).join(' '), number: s.title }, measureText: measure });
        paint(s, groups, target, fraction); lastTime = now; signature = sig; return true;
    }
    function hit(uv) {
        if (!L) return null;
        const p = uvToPx(L, uv);
        return hitTray(L, p.x, p.y);
    }
    function rayToTray(ray, pose) {
        if (!L) return { valid: false, frac: null, uv: null };
        const normal = cross(pose.right, pose.up), denominator = dot(ray.dir, normal);
        if (Math.abs(denominator) < 1e-9) return { valid: false, frac: null, uv: null };
        const distance = dot(sub(pose.center, ray.origin), normal) / denominator;
        if (distance < 0) return { valid: false, frac: null, uv: null };
        const delta = sub({ x: ray.origin.x + ray.dir.x * distance, y: ray.origin.y + ray.dir.y * distance, z: ray.origin.z + ray.dir.z * distance }, pose.center);
        const uv = { x: 0.5 + dot(delta, pose.right) / TRAY_WIDTH_M, y: 0.5 + dot(delta, pose.up) / (TRAY_WIDTH_M * L.size.h / L.size.w) };
        const px = uv.x * L.size.w, bar = L.bar;
        const frac = Math.min(1, Math.max(0, (px - bar.x) / bar.w));
        return { valid: true, frac, uv };
    }
    function show(now) { shown = true; idleSince = now; deadline = now + TRAY_AUTOHIDE_MS; signature = null; }
    function hide() { shown = false; idleSince = null; }
    function tick(now, { playing, pointed, dragging, holdOpen = false }) {
        if (!shown) return;
        const idle = playing && !pointed && !dragging && !holdOpen;
        if (!idle) { idleSince = null; return; }
        if (idleSince === null) idleSince = now;
        if (now >= deadline && now - idleSince >= TRAY_AUTOHIDE_MS) hide();
    }
    function enter(now) { if (!entered) { entered = true; show(now); deadline = now + ENTRY_SHOW_MS; } }
    return { draw, hit, layout: () => L, rayToTray, show, hide,
        toggle: (now) => shown ? hide() : show(now), enter, visible: () => shown, tick };
}
