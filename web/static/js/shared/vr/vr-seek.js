// TASK-223-T5b：跳轉累加／關鍵影格吸附／搖桿重複觸發（純邏輯，時鐘參數注入）。
// INV-J1：推住期間只累加；唯一提交點是 poll()，且須最後輸入／touch 起滿 settleMs。

function clamp(n, lo, hi) {
    return Math.min(hi, Math.max(lo, n));
}

/** @param {number[]} keys @param {number} t @param {number} dir @param {number} duration */
export function snapToKey(keys, t, dir, duration) {
    t = clamp(t, 0, duration - 0.5);
    if (!keys.length) return t;
    let lo = 0;
    let hi = keys.length - 1;
    while (lo < hi) {
        const m = (lo + hi + 1) >> 1;
        if (keys[m] <= t) lo = m;
        else hi = m - 1;
    }
    const a = keys[lo];
    const b = keys[lo + 1];
    let k = a;
    if (dir === 0 && b !== undefined && b - t < t - a) k = b;
    if (dir === 1 && b !== undefined && a < t) k = b;
    return clamp(Math.max(0, k) + 0.01, 0, Math.max(0, duration - 0.5));
}

/** @param {{from:number,sum:number,keys:number[],duration:number}} opts */
export function commitTarget({ from, sum, keys, duration }) {
    if (sum === 0) return null;
    const dir = Math.sign(sum);
    const want = clamp(from + sum, 0, duration - 0.5);
    let t = snapToKey(keys, want, 0, duration);
    if ((t - from) * dir < 1) t = snapToKey(keys, want, dir, duration);
    if ((t - from) * dir < 1) t = want;
    return t;
}

/** @param {{settleMs?:number}} [opts] */
export function createSeeker({ settleMs = 400 } = {}) {
    let from;
    let sum = 0;
    let lastAt = 0;
    let want = 0;

    return {
        add(sec, now, { current } = {}) {
            if (from === undefined) from = current;
            sum += sec;
            lastAt = now;
            want = from + sum;
        },
        touch(now) {
            lastAt = now;
        },
        poll(now, { keys = [], duration } = {}) {
            if (from === undefined) return null;
            if (now - lastAt < settleMs) return null;
            // sum===0：仍重置狀態（下一輪 add 才會吃新 current），不回 target
            if (sum === 0) {
                from = undefined;
                sum = 0;
                want = 0;
                return null;
            }
            const target = commitTarget({ from, sum, keys, duration });
            from = undefined;
            sum = 0;
            want = 0;
            return target == null ? null : { target };
        },
        preview() {
            return { sum, want };
        },
        reset() {
            from = undefined;
            sum = 0;
            want = 0;
            lastAt = 0;
        },
    };
}

/** @param {{firstMs?:number,repeatMs?:number}} [opts] */
export function createStickRepeater({ firstMs = 600, repeatMs = 250 } = {}) {
    let held = false;
    let due = 0;
    return {
        step(dir, now) {
            if (!dir) {
                held = false;
                return 0;
            }
            if (!held) {
                held = true;
                due = now + firstMs;
                return dir;
            }
            if (now >= due) {
                due = now + repeatMs;
                return dir;
            }
            return 0;
        },
    };
}

/** |x|>=0.7 → 左右（y=0）；否則 |y|>=0.4 → 上下（y 連續量）；其餘 0。 */
export function classifyStick(x, y) {
    if (Math.abs(x) >= 0.7) return { x: Math.sign(x), y: 0 };
    if (Math.abs(y) >= 0.4) return { x: 0, y };
    return { x: 0, y: 0 };
}
