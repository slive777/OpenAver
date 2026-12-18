// TASK-224b-T2：推住旗標＋兩段合併窗＋repeater STICK_REARM（純邏輯，時鐘參數注入）。
// INV-J1／F1：pushing 期間 poll 恆 null；放開後去抖與提交共用同一段 settle。

import { STICK_STEP } from './vr-stick.js';

export const TAP_SETTLE_MS = 250;
export const HELD_SETTLE_MS = 80;
export const HOLD_AS_PUSH_MS = 300;
export const STICK_REARM = 0.5;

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

export function createSeeker() {
    let from;
    let sum = 0;
    let lastAt = 0;
    let want = 0;
    let pushing = false;
    let pushStart = null;
    let heldMs = 0;
    let releaseAt = null;

    function clearCommit() {
        from = undefined;
        sum = 0;
        want = 0;
        heldMs = 0;
        releaseAt = null;
        pushStart = null;
    }

    return {
        add(sec, now, { current } = {}) {
            if (from === undefined) from = current;
            sum += sec;
            lastAt = now;
            want = from + sum;
        },
        /**
         * @param {boolean} isPushing 任一手有效水平輸入中（擋提交）
         * @param {boolean} stickHeld 任一手 repeater 仍 held（同一個 held 區間）
         * @param {number} now
         */
        setPushing(isPushing, stickHeld, now) {
            // 推住長度只跟 repeater held 區間：中斷後才重開 pushStart
            if (stickHeld) {
                if (pushStart == null) pushStart = now;
            } else if (pushStart != null) {
                heldMs = now - pushStart;
                pushStart = null;
            }

            if (isPushing) {
                if (!pushing) releaseAt = null;
                pushing = true;
                return;
            }
            if (pushing) releaseAt = now;
            pushing = false;
        },
        poll(now, { keys = [], duration } = {}) {
            if (from === undefined) return null;
            if (pushing) return null;
            // 進行中的 held 區間也算進「推住多久」（例如仍在 0.5–0.7 抖）
            const boutMs = pushStart != null ? now - pushStart : heldMs;
            const anchor = releaseAt == null ? lastAt : Math.max(releaseAt, lastAt);
            const long = releaseAt != null && releaseAt >= lastAt && boutMs >= HOLD_AS_PUSH_MS;
            const settle = long ? HELD_SETTLE_MS : TAP_SETTLE_MS;
            if (now - anchor < settle) return null;
            if (sum === 0) {
                clearCommit();
                return null;
            }
            const target = commitTarget({ from, sum, keys, duration });
            clearCommit();
            return target == null ? null : { target };
        },
        preview() {
            return { sum, want };
        },
        reset() {
            clearCommit();
            pushing = false;
            lastAt = 0;
        },
    };
}

/** @param {{firstMs?:number,repeatMs?:number}} [opts] */
export function createStickRepeater({ firstMs = 600, repeatMs = 250 } = {}) {
    let held = false;
    let due = 0;
    let lastDir = 0;
    let belowSince = null;

    return {
        /**
         * @param {number} raw Math.abs(原始水平量)
         * @param {number} dir 有效水平輸入（經方向鎖，-1／0／1）
         * @param {number} now
         */
        step(raw, dir, now) {
            if (held && dir !== 0 && lastDir !== 0 && dir !== lastDir) {
                held = false;
                belowSince = null;
                lastDir = 0;
            }

            if (held) {
                if (raw < STICK_REARM) held = false;
                if (!held) {
                    belowSince = null;
                    lastDir = 0;
                    return 0;
                }
                if (raw < STICK_STEP) {
                    if (belowSince == null) belowSince = now;
                    if (now - belowSince >= HELD_SETTLE_MS) {
                        held = false;
                        belowSince = null;
                        lastDir = 0;
                    }
                    // 等待解除期間 retained held，但不產生 repeat
                    return 0;
                }
                belowSince = null;
                if (dir !== 0) lastDir = dir;
                if (now >= due) {
                    due = now + repeatMs;
                    return dir;
                }
                return 0;
            }

            if (!dir) return 0;
            held = true;
            lastDir = dir;
            belowSince = null;
            due = now + firstMs;
            return dir;
        },
        isHeld() {
            return held;
        },
        reset() {
            held = false;
            due = 0;
            lastDir = 0;
            belowSince = null;
        },
    };
}
