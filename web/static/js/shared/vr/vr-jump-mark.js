// TASK-224a-T3：剛才位置記號狀態機（純邏輯，時鐘與向量由呼叫端注入）。
export const JUMP_MARK_MIN_SEC = 30;

/** @param {{minSec?:number}} [opts] */
export function createJumpMark({ minSec = JUMP_MARK_MIN_SEC } = {}) {
    let mark = null;
    return {
        get() {
            return mark;
        },
        commitScrub(from, to) {
            if (Math.abs(to - from) < minSec) return false;
            mark = from;
            return true;
        },
        jumpBack(current) {
            if (mark == null) return null;
            const prev = mark;
            mark = current;
            return prev;
        },
        clear() {
            mark = null;
        },
    };
}
