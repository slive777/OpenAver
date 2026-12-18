// TASK-224a-T3：誰是「正在用」的手把（純邏輯，方向向量參數注入）。
export const ACTIVE_ROT_DEG = 1.5;

/** @param {{rotDeg?:number}} [opts] */
export function createActivity({ rotDeg = ACTIVE_ROT_DEG } = {}) {
    const anchors = new Map();
    let last = null;
    return {
        update(id, dir, input = false, hold = false) {
            let moved = false;
            if (dir != null) {
                const anchor = anchors.get(id);
                if (anchor == null) {
                    anchors.set(id, dir);
                } else {
                    const dot = Math.max(-1, Math.min(1,
                        anchor.x * dir.x + anchor.y * dir.y + anchor.z * dir.z));
                    const deg = (Math.acos(dot) * 180) / Math.PI;
                    if (deg >= rotDeg) {
                        moved = true;
                        anchors.set(id, dir);
                    }
                }
            } else {
                anchors.delete(id);
            }
            if ((moved && !hold) || input) last = id;
        },
        current() {
            return last;
        },
        forget(id) {
            anchors.delete(id);
            if (last === id) last = null;
        },
    };
}
