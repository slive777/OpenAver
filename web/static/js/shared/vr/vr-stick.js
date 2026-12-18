// TASK-224a-T1：搖桿方向鎖（INV-S1）純函式。

export const STICK_STEP = 0.7;
export const STICK_VERT = 0.4;
export const STICK_CENTER = 0.3;

/** @param {{step?:number,vert?:number,center?:number}} [opts] */
export function createStickLock({ step = STICK_STEP, vert = STICK_VERT, center = STICK_CENTER } = {}) {
    let lock = null;

    return {
        read(x, y) {
            if (lock !== null) {
                if (Math.abs(x) < center && Math.abs(y) < center) lock = null;
            }

            if (lock === null) {
                const ax = Math.abs(x);
                const ay = Math.abs(y);
                if (ax < step && ay < vert) return { x: 0, y: 0 };
                lock = ax >= ay ? 'h' : 'v';
            }

            if (lock === 'h') {
                return { x: Math.abs(x) >= step ? Math.sign(x) : 0, y: 0 };
            }
            return { x: 0, y: Math.abs(y) >= vert ? y : 0 };
        },
        reset() {
            lock = null;
        },
    };
}
