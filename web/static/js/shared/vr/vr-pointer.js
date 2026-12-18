// TASK-224a-T8a：指標線／游標點／hover（three 由參數注入）。
import { createActivity } from './vr-activity.js';
import { STICK_STEP, STICK_VERT } from './vr-stick.js';

export const LINE_RENDER_ORDER = 11;
export const DOT_RENDER_ORDER = 12;
export const MISS_LEN_M = 3;
export const DOT_RADIUS_M = 0.009;

export function padActive(pad) {
    if (!pad) return false;
    if (pad.buttons?.some((b) => b?.pressed)) return true;
    const a2 = Math.abs(pad.axes?.[2] ?? 0);
    const a3 = Math.abs(pad.axes?.[3] ?? 0);
    return a2 >= STICK_STEP || a3 >= STICK_VERT;
}

export function createPointers({ three, scene, mesh, isOpen, hitId, layout }) {
    const activity = createActivity();
    const entries = [];
    const raycaster = new three.Raycaster();
    const matrix = new three.Matrix4();
    const origin = new three.Vector3();
    const dir = new three.Vector3();
    const local = new three.Vector3();
    const world = new three.Vector3();
    let pointed = false;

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
        if (!isOpen()) return null;
        controller.updateMatrixWorld(true);
        readRay(controller);
        raycaster.ray.origin.copy(origin);
        raycaster.ray.direction.copy(dir);
        return raycaster.intersectObject(mesh)[0]?.uv ?? null;
    }

    function frame(inputs) {
        const open = isOpen();
        let hover = null;
        pointed = false;
        const current = activity.current();
        const currentEntry = current != null ? entries.find((e) => e.id === current) : null;
        const hold = Boolean(
            open && current != null && currentEntry != null
            && currentEntry._hit != null
            && currentEntry.controller.visible !== false,
        );
        for (const entry of entries) {
            const { id, line, dot, controller } = entry;
            const lost = controller.visible === false;
            const entryHold = id !== current ? hold : false;
            if (lost) {
                activity.update(id, null, Boolean(inputs?.[id]), entryHold);
            } else {
                controller.updateMatrixWorld(true);
                readRay(controller);
                activity.update(id, { x: dir.x, y: dir.y, z: dir.z }, Boolean(inputs?.[id]), entryHold);
            }
            entry._hit = null;
            line.visible = false;
            dot.visible = false;
        }
        const active = activity.current();
        for (const entry of entries) {
            if (entry.id !== active) continue;
            if (entry.controller.visible === false) continue;
            if (!open) break;
            entry.controller.updateMatrixWorld(true);
            readRay(entry.controller);
            raycaster.ray.origin.copy(origin);
            raycaster.ray.direction.copy(dir);
            const hitInfo = raycaster.intersectObject(mesh)[0] ?? null;
            entry._hit = hitInfo;
            if (hitInfo) pointed = true;
            entry.line.visible = true;
            if (hitInfo) {
                entry.line.scale.z = hitInfo.distance;
                entry.dot.visible = true;
                entry.dot.position.copy(hitInfo.point);
                hover = hitId(hitInfo.uv) ?? null;
            } else {
                entry.line.scale.z = MISS_LEN_M;
            }
        }
        return open ? hover : null;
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
        const w = mesh.geometry.parameters?.width ?? 1.3;
        const h = mesh.geometry.parameters?.height ?? 0.3516;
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
        active: () => activity.current(),
    };
}
