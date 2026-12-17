import { buildRows, layoutRow, hitTest } from './vr-panel-layout.js';

export function videoMemoryKey(path, parts = []) {
    if (parts.length) path = new URL(parts[0].url, 'http://localhost').searchParams.get('path') ?? path;
    let hash = 2166136261;
    for (const char of path) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
    return `oa-vr-video-${hash >>> 0}`;
}

export function readMemory(storage, key, fallback = {}) {
    try { return JSON.parse(storage?.getItem(key) || '{}') ?? fallback; } catch { return fallback; }
}

export function writeMemory(storage, key, value) {
    try { storage?.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
}

export function createPanel({ ctx, width, height, t, texture, mesh }) {
    let rectangles = [], visible = false, lastTouch = 0, flashUntil = 0, flashText = '';
    function draw(state) {
        const names = { seekM60: 'seek_m60', seekM10: 'seek_m10', seekP10: 'seek_p10', seekP60: 'seek_p60', play: 'play', pause: 'pause', replay: 'replay', ab: 'ab', abSetB: 'ab_set_b', abCancel: 'ab_cancel', more: 'more', leave: 'leave', partPrev: 'part_prev', partNext: 'part_next', swap: 'swap', tiltUp: 'tilt_up', tiltDown: 'tilt_down', recenter: 'recenter', curveFlat: 'curve_flat', curveMild: 'curve_mild', curveCurve: 'curve_curve', sizeDown: 'size_down', sizeUp: 'size_up', distIn: 'dist_in', distOut: 'dist_out', projToggle: state.vr ? 'proj_to_flat' : 'proj_to_180' };
        const labels = Object.fromEntries(Object.entries(names).map(([key, value]) => [key, t(`showcase.vr_player.${value}`)]));
        const rows = buildRows({ paused: false, ended: false, abState: 'none', multiPart: false, ...state, labels });
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = '#202020';
        ctx.fillRect(0, 0, width, height);
        ctx.fillStyle = '#fff'; ctx.font = '26px sans-serif';
        ctx.fillText(state.title ?? '', 20, 38, width - 40);
        ctx.fillText(`${Math.floor(state.current || 0)} / ${Math.floor(state.duration || 0)}`, 20, 80, width - 40);
        if (state.dragging) ctx.fillText(t('showcase.vr_player.drag_hint'), width / 2, 140, width / 2);
        ctx.fillStyle = '#666'; ctx.fillRect(20, 100, width - 40, 20);
        ctx.fillStyle = '#fff'; ctx.fillRect(20, 100, (width - 40) * Math.min(1, (state.current || 0) / (state.duration || 1)), 20);
        if (state.multiPart) ctx.fillText(t('showcase.vr_player.part_label').replace('{index}', state.partIndex + 1).replace('{count}', state.partCount), width / 2, 80);
        rectangles = [];
        for (const [index, row] of [rows.main, rows.settings].entries()) {
            if (!row) continue;
            const rects = layoutRow(row, { x: 20, y: 150 + index * 80, width: width - 40, height: 60, gap: 5, fontPx: 30, minFontPx: 8, padding: 4, measureText: (label, size) => { ctx.font = `${size}px sans-serif`; return ctx.measureText(label).width; } });
            rectangles.push(...rects);
            rects.forEach((rect, i) => { ctx.fillStyle = '#444'; ctx.fillRect(rect.x, rect.y, rect.w, rect.h); ctx.fillStyle = '#fff'; ctx.font = `${rect.fontPx}px sans-serif`; ctx.fillText(row[i].label, rect.x + 4, rect.y + 40, rect.w - 8); });
        }
        if (texture) texture.needsUpdate = true;
    }
    function show(now) { visible = true; lastTouch = now; if (mesh) mesh.visible = true; }
    function hide() { visible = false; if (mesh) mesh.visible = false; }
    return { draw, rects: () => rectangles, hit: uv => hitTest(rectangles, uv.x * width, (1 - uv.y) * height),
        show, hide, visible: () => visible, touch: now => { lastTouch = now; }, progress: uv => uv.y <= 1 - 100 / height && uv.y >= 1 - 120 / height ? Math.max(0, Math.min(1, (uv.x * width - 20) / (width - 40))) : null,
        flash(text, now) { flashText = text; flashUntil = now + 1200; },
        tick(now, playing) { if (visible && playing && now - lastTouch >= 4000) hide(); if (flashUntil && now >= flashUntil) { flashUntil = 0; flashText = ''; } },
        flashText: () => flashText };
}
