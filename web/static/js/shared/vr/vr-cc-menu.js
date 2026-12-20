// 字幕選單純函式與清單工廠（不 import three、不讀全域）。
import { TRAY_COLORS } from './vr-tray.js';
import { drawIcon } from './vr-icons.js';
import { TRAY_CANVAS, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { configureUiTexture, uiTexturePx, TRAY_TEX_SCALE } from './vr-upload.js';

export const CC_MENU = Object.freeze({
    widthM: 0.34,
    rowM: 0.062,
    padM: 0.01,
    gapM: 0.012,
    maxLabels: 6,
    fontPx: 28,
});

const TRAY_H_M = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
const PANEL_PX_PER_M = TRAY_CANVAS.w;
const menuHeightM = (rowCount) => rowCount * CC_MENU.rowM + 2 * CC_MENU.padM;
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));

export const ccMode = (count) => (count > 1 ? 'menu' : count === 1 ? 'toggle' : 'none');

export function buildCcRows({ labels, on, label, offText, more }) {
    const list = Array.isArray(labels) ? labels : [];
    const rows = [{ id: 'cc:off', text: offText, checked: !on }];
    const shown = list.slice(0, CC_MENU.maxLabels);
    for (let i = 0; i < shown.length; i++) {
        rows.push({ id: `cc:${i}`, text: shown[i], checked: Boolean(on) && shown[i] === label });
    }
    if (list.length > CC_MENU.maxLabels) {
        rows.push({ id: null, text: more(list.length - CC_MENU.maxLabels), checked: false });
    }
    return rows;
}

export function ccRowIndex(rowCount, uvY) {
    if (!rowCount || rowCount <= 0 || !Number.isFinite(uvY)) return -1;
    const h = menuHeightM(rowCount);
    const fromTop = (1 - uvY) * h;
    const inner = fromTop - CC_MENU.padM;
    if (inner < 0 || inner >= rowCount * CC_MENU.rowM) return -1;
    const idx = Math.floor(inner / CC_MENU.rowM);
    return idx >= 0 && idx < rowCount ? idx : -1;
}

export function drawCcMenu(ctx, Path2DCtor, rows, { width, height, scale = 1 }) {
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = TRAY_COLORS.fill;
    ctx.beginPath();
    ctx.roundRect(0, 0, width, height, 14);
    ctx.fill();
    ctx.strokeStyle = TRAY_COLORS.border;
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.roundRect(1, 1, width - 2, height - 2, 14);
    ctx.stroke();

    const rowH = CC_MENU.rowM * PANEL_PX_PER_M;
    const padPx = CC_MENU.padM * PANEL_PX_PER_M;
    ctx.font = `${CC_MENU.fontPx}px sans-serif`;
    ctx.textAlign = 'left';
    ctx.textBaseline = 'middle';
    const maxW = Math.max(0, width - 58 - 16);
    for (let i = 0; i < rows.length; i++) {
        const r = rows[i];
        const cy = padPx + (i + 0.5) * rowH;
        if (r.checked) {
            drawIcon(ctx, Path2DCtor, 'check', { x: 18, y: cy - 14, size: 28, color: TRAY_COLORS.ink });
        }
        ctx.fillStyle = r.id == null ? TRAY_COLORS.ink3 : TRAY_COLORS.ink;
        ctx.fillText(String(r.text ?? ''), 58, cy, maxW);
    }
}

export function createCcMenu(deps) {
    const { three, trayMesh, makeCanvas, Path2D, uploader, texts } = deps;
    const panelMat = new three.MeshBasicMaterial({ map: null, transparent: true, depthTest: false });
    const hoverMat = new three.MeshBasicMaterial({
        color: 0xffffff, opacity: 0.10, transparent: true, depthTest: false,
    });
    const hoverGeo = new three.PlaneGeometry(CC_MENU.widthM - 2 * CC_MENU.padM, CC_MENU.rowM);
    const hoverPlate = new three.Mesh(hoverGeo, hoverMat);
    hoverPlate.renderOrder = 10.5;
    hoverPlate.visible = false;

    const emptyTargets = [];
    let panel = null;
    let ctx = null;
    let texture = null;
    let geometry = null;
    let logicalW = Math.round(CC_MENU.widthM * PANEL_PX_PER_M);
    let logicalH = 0;
    let surfaceRows = 0;
    let rows = [];
    let opened = false;
    let disposed = false;
    let lastRev = null;
    const hitFn = (uv) => {
        if (!uv) return null;
        const idx = ccRowIndex(rows.length, uv.y);
        return idx >= 0 ? (rows[idx]?.id ?? null) : null;
    };
    const openTargets = [{ mesh: null, id: 'ccmenu', asTray: true, hitId: hitFn }];

    function currentCcBtn() {
        const L = deps.layout?.();
        if (!L || !Array.isArray(L.buttons)) return null;
        const btn = L.buttons.find((b) => b.id === 'cc');
        return btn ? { btn, size: L.size } : null;
    }

    function computeRows(st) {
        return buildCcRows({
            labels: st.labels, on: st.on, label: st.label,
            offText: texts.off, more: texts.more,
        });
    }

    function disposeSurface() {
        if (panel) {
            panel.remove(hoverPlate);
            trayMesh.remove(panel);
            panel = null;
        }
        geometry?.dispose(); geometry = null;
        texture?.dispose(); texture = null;
        ctx = null;
        surfaceRows = 0;
        openTargets[0].mesh = null;
    }

    function ensureSurface(rowCount) {
        if (panel && surfaceRows === rowCount) return;
        disposeSurface();
        const hM = menuHeightM(rowCount);
        logicalW = Math.round(CC_MENU.widthM * PANEL_PX_PER_M);
        logicalH = Math.round(hM * PANEL_PX_PER_M);
        const px = uiTexturePx({ w: logicalW, h: logicalH }, TRAY_TEX_SCALE);
        const canvas = makeCanvas();
        canvas.width = px.w;
        canvas.height = px.h;
        ctx = canvas.getContext('2d');
        texture = new three.CanvasTexture(canvas);
        configureUiTexture(texture, three, { mipmaps: false });
        panelMat.map = texture;
        panelMat.needsUpdate = true;
        geometry = new three.PlaneGeometry(CC_MENU.widthM, hM);
        panel = new three.Mesh(geometry, panelMat);
        panel.renderOrder = 10;
        panel.visible = false;
        panel.add(hoverPlate);
        trayMesh.add(panel);
        surfaceRows = rowCount;
        openTargets[0].mesh = panel;
    }

    function paintAndUpload() {
        if (!ctx || !texture) return;
        drawCcMenu(ctx, Path2D, rows, { width: logicalW, height: logicalH, scale: TRAY_TEX_SCALE });
        uploader.upload(texture);
    }

    function placePanel(found) {
        if (!panel || !found) return;
        const { btn, size } = found;
        const rawX = ((btn.x + btn.w / 2) / size.w - 0.5) * TRAY_WIDTH_M;
        const limit = 0.5 - CC_MENU.widthM / 2;
        const x = clamp(rawX, -limit, limit);
        const hM = menuHeightM(surfaceRows);
        panel.position.set(x, TRAY_H_M / 2 + CC_MENU.gapM + hM / 2, 0.002);
    }

    function rowLocalY(index) {
        const hM = menuHeightM(surfaceRows);
        return hM / 2 - CC_MENU.padM - (index + 0.5) * CC_MENU.rowM;
    }

    function close() {
        opened = false;
        if (panel) panel.visible = false;
        hoverPlate.visible = false;
    }

    function open() {
        if (disposed || opened) return;
        const st = deps.getState?.();
        const found = currentCcBtn();
        if (!st || st.count < 2 || !found) return;
        deps.closeWalls();
        deps.cancelSimilar();
        opened = true;
        rows = computeRows(st);
        ensureSurface(rows.length);
        paintAndUpload();
        placePanel(found);
        panel.visible = true;
        hoverPlate.visible = false;
        lastRev = deps.revision?.() ?? null;
    }

    function toggle() {
        if (opened) close();
        else open();
    }

    function pick(x) {
        if (disposed) return;
        const st = deps.getState?.();
        if (x === 'off') {
            deps.off?.();
        } else if (Number.isInteger(x) && Array.isArray(st?.labels) && x >= 0 && x < st.labels.length) {
            deps.select?.(st.labels[x]);
        }
        close();
    }

    function frame(input) {
        if (disposed || !opened) return;
        if (!input?.trayVisible) { close(); return; }
        const st = deps.getState?.();
        const found = currentCcBtn();
        if (!st || st.count < 2 || !found) { close(); return; }
        const rev = deps.revision?.() ?? null;
        if (rev !== lastRev) {
            rows = computeRows(st);
            ensureSurface(rows.length);
            paintAndUpload();
            panel.visible = true;
            lastRev = rev;
        }
        placePanel(found);
    }

    function setHover(id) {
        if (disposed || !opened || !panel || id == null) {
            hoverPlate.visible = false;
            return;
        }
        const idx = rows.findIndex((r) => r.id != null && r.id === id);
        if (idx < 0) {
            hoverPlate.visible = false;
            return;
        }
        hoverPlate.position.set(0, rowLocalY(idx), 0.001);
        hoverPlate.visible = true;
    }

    function targets() {
        return !disposed && opened && panel ? openTargets : emptyTargets;
    }

    function pointOf(id) {
        if (disposed || !opened || !panel || id == null) return null;
        const idx = rows.findIndex((r) => r.id === id);
        if (idx < 0) return null;
        panel.updateWorldMatrix(true, false);
        const wp = panel.localToWorld(new three.Vector3(0, rowLocalY(idx), 0));
        return { x: wp.x, y: wp.y, z: wp.z };
    }

    function state() {
        return { open: opened, visible: Boolean(panel?.visible), rows: rows.length };
    }

    function dispose() {
        if (disposed) return;
        disposed = true;
        close();
        disposeSurface();
        hoverGeo.dispose();
        hoverMat.dispose();
        panelMat.dispose();
    }

    return {
        open, close, toggle, isOpen: () => opened,
        pick, frame, setHover, targets, pointOf, state, dispose,
    };
}
