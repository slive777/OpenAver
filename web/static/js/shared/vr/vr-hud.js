// TASK-224a-T6 HUD model and canvas draw (no mesh).
import { TRAY_COLORS } from './vr-tray.js';
import { formatClock, formatSigned } from './vr-format.js';

export const HUD_DROP_RAD = 0.2;
export const HUD_DIST_M = 1.4;
export const LOADING_HUD_DELAY_MS = 300;
export const HUD_CANVAS = { w: 528, h: 106 };

const FONT_PX = 30;
const PILL_H = 46;
const PAD_X = 23;
const RING_GAP = 12;

export function formatHudSeek(delta, target, t) {
    const time = formatClock(target);
    if (Math.abs(delta) < 60) {
        const n = Math.trunc(delta);
        const signed = n > 0 ? `+${n}` : `${n}`;
        return t('showcase.vr_player.hud_seek_sec')
            .replace('{delta}', signed)
            .replace('{time}', time);
    }
    return t('showcase.vr_player.hud_seek_clock')
        .replace('{delta}', formatSigned(delta))
        .replace('{time}', time);
}

export function createHud({ ctx, t, measureText, scale = 1 }) {
    const measure = measureText || ((value, px) => {
        ctx.font = `${px}px sans-serif`;
        return ctx.measureText(value).width;
    });
    let seekingSince = null;
    let signature = null;

    function model(s, now) {
        if (s.seeking) {
            if (seekingSince == null) seekingSince = now;
        } else {
            seekingSince = null;
        }
        const exitOn = s.exit != null;
        const seekOn = !s.trayVisible && Number.isFinite(s.seekDelta) && s.seekDelta !== 0;
        const zoomOn = !s.trayVisible && !!s.zoomHint;
        const loadingElapsed = seekingSince != null && (now - seekingSince) >= LOADING_HUD_DELAY_MS;
        const noticeOn = s.notice === 'unplayable' && !s.trayVisible;
        const loadingOn = (loadingElapsed || s.notice === 'loading')
            && !s.trayVisible;
        let mode = null;
        if (exitOn) mode = 'exit';
        else if (noticeOn) mode = 'notice';
        else if (seekOn) mode = 'seek';
        else if (zoomOn) mode = 'zoom';
        else if (loadingOn) mode = 'loading';
        let text = '';
        if (mode === 'exit') {
            text = t('showcase.vr_player.hud_exit').replace('{key}', s.exit.key);
        } else if (mode === 'notice') {
            text = t('showcase.vr_player.unplayable');
        } else if (mode === 'seek') {
            text = formatHudSeek(s.seekDelta, s.seekTarget, t);
        } else if (mode === 'zoom') {
            text = s.zoomHint;
        } else if (mode === 'loading') {
            text = t('showcase.vr_player.loading');
        }
        return { mode, text, loading: Boolean(loadingElapsed) };
    }

    function fillText(value, x, y, color, align, maxWidth) {
        ctx.fillStyle = color;
        ctx.font = `${FONT_PX}px sans-serif`;
        ctx.textAlign = align;
        ctx.textBaseline = 'middle';
        ctx.fillText(value, x, y, maxWidth);
    }

    function paint(mode, text, progress) {
        const C = TRAY_COLORS;
        const { w: cw, h: ch } = HUD_CANVAS;
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
        ctx.clearRect(0, 0, cw, ch);

        const ringOn = mode === 'exit';
        const ringD = PILL_H * 0.6;
        const ringR = ringD / 2;
        const textW = measure(text, FONT_PX);
        const contentW = ringOn ? ringD + RING_GAP + textW : textW;
        const pillW = Math.min(cw, contentW + PAD_X * 2);
        const pillX = (cw - pillW) / 2;
        const pillY = (ch - PILL_H) / 2;

        ctx.fillStyle = C.fill;
        ctx.beginPath();
        ctx.roundRect(pillX, pillY, pillW, PILL_H, PILL_H / 2);
        ctx.fill();
        ctx.strokeStyle = C.border;
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.roundRect(pillX, pillY, pillW, PILL_H, PILL_H / 2);
        ctx.stroke();

        const midY = pillY + PILL_H / 2;
        let x = pillX + (pillW - Math.min(contentW, pillW - PAD_X * 2)) / 2;

        if (ringOn) {
            const cx = x + ringR;
            const cy = midY;
            progress = Math.min(1, Math.max(0, progress));
            ctx.strokeStyle = C.track;
            ctx.lineWidth = ringD * 3 / 30;
            ctx.lineCap = 'round';
            ctx.beginPath();
            ctx.arc(cx, cy, ringR - ctx.lineWidth / 2, 0, Math.PI * 2);
            ctx.stroke();
            const start = -Math.PI / 2;
            const end = start + Math.PI * 2 * progress;
            ctx.strokeStyle = '#fff';
            ctx.beginPath();
            ctx.arc(cx, cy, ringR - ctx.lineWidth / 2, start, end);
            ctx.stroke();
            x += ringD + RING_GAP;
        }

        const maxText = Math.max(8, pillX + pillW - PAD_X - x);
        const arrow = text.indexOf('→');
        if (mode === 'seek' && arrow >= 0) {
            const left = text.slice(0, arrow);
            const right = text.slice(arrow);
            const leftW = measure(left, FONT_PX);
            fillText(left, x, midY, C.ink, 'left', Math.min(leftW, maxText));
            fillText(right, x + leftW, midY, C.ink2, 'left', Math.max(8, maxText - leftW));
        } else {
            fillText(text, x, midY, C.ink, 'left', maxText);
        }
    }

    function draw(s, now) {
        const { mode, text, loading } = model(s, now);
        if (mode == null) {
            signature = null;
            return { mode: null, text: '', redrawn: false, loading };
        }
        const progress = s.exit ? s.exit.progress : 0;
        const sig = `${mode}|${text}|${Math.round(progress * 60)}`;
        if (sig === signature) return { mode, text, redrawn: false, loading };
        paint(mode, text, progress);
        signature = sig;
        return { mode, text, redrawn: true, loading };
    }

    return { model, draw };
}
