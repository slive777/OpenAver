// 指標線／游標點／hover（three 由參數注入）。
// 多目標取近（托盤＋targets），hovered() 給牆高亮。
import { createActivity } from './vr-activity.js';
import { STICK_STEP, STICK_VERT } from './vr-stick.js';
import { TRAY_CANVAS, TRAY_WIDTH_M } from './vr-tray-layout.js';

export const LINE_RENDER_ORDER = 11;
export const DOT_RENDER_ORDER = 12;
export const MISS_LEN_M = 3;
const DOT_RADIUS_M = 0.009;

export function padActive(pad) {
    if (!pad) return false;
    if (pad.buttons?.some((b) => b?.pressed)) return true;
    const a2 = Math.abs(pad.axes?.[2] ?? 0);
    const a3 = Math.abs(pad.axes?.[3] ?? 0);
    return a2 >= STICK_STEP || a3 >= STICK_VERT;
}

export function createPointers({ three, scene, mesh, isOpen, hitId, layout, targets }) {
    const activity = createActivity();
    const entries = [];
    const raycaster = new three.Raycaster();
    const matrix = new three.Matrix4();
    const origin = new three.Vector3();
    const dir = new three.Vector3();
    const local = new three.Vector3();
    const world = new three.Vector3();
    let pointed = false;
    let hoveredId = null;

    // Reused so frame() allocates nothing when walls are absent.
    const emptyExtra = [];
    const getExtra = typeof targets === 'function' ? targets : () => emptyExtra;
    const trayEntry = { mesh, id: 'tray' };
    const trayOnly = [trayEntry];
    const combined = [];
    const meshList = [];

    function makeLine() {
        const geometry = new three.BufferGeometry().setFromPoints([
            new three.Vector3(0, 0, 0), new three.Vector3(0, 0, -1),
        ]);
        const material = new three.LineBasicMaterial({
            color: 0xffffff, opacity: 0.6, transparent: true, depthTest: false,
        });
        const line = new three.Line(geometry, material);
        line.renderOrder = LINE_RENDER_ORDER;
        line.visible = false;
        return line;
    }

    function makeDot() {
        const geometry = new three.SphereGeometry(DOT_RADIUS_M, 16, 12);
        const material = new three.MeshBasicMaterial({ color: 0xffffff, depthTest: false });
        const dot = new three.Mesh(geometry, material);
        dot.renderOrder = DOT_RENDER_ORDER;
        dot.visible = false;
        return dot;
    }

    function readRay(controller) {
        matrix.identity().extractRotation(controller.matrixWorld);
        origin.setFromMatrixPosition(controller.matrixWorld);
        dir.set(0, 0, -1).applyMatrix4(matrix).normalize();
    }

    function targetList() {
        const extra = getExtra();
        const open = isOpen();
        if (!open) return extra.length ? extra : emptyExtra;
        if (!extra.length) return trayOnly;
        combined.length = 0;
        combined.push(trayEntry);
        for (let i = 0; i < extra.length; i++) combined.push(extra[i]);
        return combined;
    }

    function pickTarget(controller) {
        const list = targetList();
        if (!list.length) return null;
        controller.updateMatrixWorld(true);
        readRay(controller);
        raycaster.ray.origin.copy(origin);
        raycaster.ray.direction.copy(dir);
        meshList.length = 0;
        for (let i = 0; i < list.length; i++) {
            const t = list[i];
            if (t.mesh !== mesh) t.mesh.updateWorldMatrix(true, false);
            meshList.push(t.mesh);
        }
        const meshes = meshList;
        const hits = raycaster.intersectObjects(meshes, false);
        if (!hits.length) return null;
        const first = hits[0];
        let entry = null;
        for (let i = 0; i < list.length; i++) {
            if (list[i].mesh === first.object) { entry = list[i]; break; }
        }
        if (!entry) return null;
        const tray = entry.mesh === mesh || entry.asTray === true;
        const id = entry.mesh === mesh
            ? (hitId(first.uv) ?? 'tray')
            : typeof entry.hitId === 'function' ? (entry.hitId(first.uv) ?? 'tray') : entry.id;
        return { id, uv: first.uv, point: first.point, distance: first.distance, tray };
    }

    function add(controller) {
        const id = entries.length;
        const line = makeLine();
        const dot = makeDot();
        controller.add(line);
        scene.add(dot);
        entries.push({ controller, id, line, dot });
    }

    function forget(controller) {
        const entry = entries.find((e) => e.controller === controller);
        if (!entry) return;
        activity.forget(entry.id);
        entry.line.visible = false;
        entry.dot.visible = false;
    }

    function hit(controller) {
        return pickTarget(controller);
    }

    function frame(inputs) {
        hoveredId = null;
        let hover = null;
        pointed = false;
        for (const entry of entries) {
            const { id, line, dot, controller } = entry;
            const lost = controller.visible === false;
            if (lost) {
                activity.update(id, null, Boolean(inputs?.[id]));
            } else {
                controller.updateMatrixWorld(true);
                readRay(controller);
                activity.update(id, { x: dir.x, y: dir.y, z: dir.z }, Boolean(inputs?.[id]));
            }
            line.visible = false;
            dot.visible = false;
        }
        const active = activity.current();
        for (const entry of entries) {
            if (entry.id !== active) continue;
            if (entry.controller.visible === false) continue;
            const list = targetList();
            if (!list.length) break;
            const hitInfo = pickTarget(entry.controller);
            entry.line.visible = true;
            if (hitInfo) {
                entry.line.scale.z = hitInfo.distance;
                entry.dot.visible = true;
                entry.dot.position.copy(hitInfo.point);
                hoveredId = hitInfo.id;
                if (hitInfo.tray) {
                    pointed = true;
                    hover = hitInfo.id === 'tray' ? null : hitInfo.id;
                }
            } else {
                entry.line.scale.z = MISS_LEN_M;
            }
        }
        return hover;
    }

    function state() {
        return entries.map((e) => ({
            id: e.id, drawLine: e.line.visible, drawDot: e.dot.visible,
        }));
    }

    function trayPoint(id, frac) {
        const L = layout?.();
        if (!L || !mesh) return null;
        let cx; let cy;
        if (id === 'bar' && L.bar) {
            const f = frac == null ? 0.5 : frac;
            cx = L.bar.x + L.bar.w * f; cy = L.bar.y + L.bar.h / 2;
        } else if (id === 'mark' && L.mark) {
            cx = L.mark.x + L.mark.w / 2; cy = L.mark.y + L.mark.h / 2;
        } else {
            const button = L.buttons?.find((b) => b.id === id);
            if (!button) return null;
            cx = button.x + button.w / 2; cy = button.y + button.h / 2;
        }
        const size = L.size;
        const u = cx / size.w;
        const v = 1 - cy / size.h;
        const w = mesh.geometry.parameters?.width ?? TRAY_WIDTH_M;
        const h = mesh.geometry.parameters?.height ?? TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
        local.set((u - 0.5) * w, (v - 0.5) * h, 0);
        mesh.updateWorldMatrix(true, false);
        mesh.localToWorld(world.copy(local));
        return { x: world.x, y: world.y, z: world.z };
    }

    function pose(i) {
        const entry = entries[i];
        if (!entry) return null;
        entry.controller.updateMatrixWorld(true);
        readRay(entry.controller);
        return {
            origin: { x: origin.x, y: origin.y, z: origin.z },
            dir: { x: dir.x, y: dir.y, z: dir.z },
        };
    }

    function dispose() {
        for (const entry of entries) {
            entry.controller.remove(entry.line);
            scene.remove(entry.dot);
            entry.line.geometry.dispose();
            entry.line.material.dispose();
            entry.dot.geometry.dispose();
            entry.dot.material.dispose();
        }
        entries.length = 0;
    }

    return {
        add, forget, hit, frame, state, trayPoint, pose, dispose,
        pointing: () => pointed,
        hovered: () => hoveredId,
        active: () => activity.current(),
    };
}
