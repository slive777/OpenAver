// TASK-224b-T6b：換片 notice 狀態（純邏輯）

export const NOTICE_MS = 4000;

export function createNotice(opts = {}) {
    const noticeMs = opts.noticeMs ?? NOTICE_MS;
    const loadingDelayMs = opts.loadingDelayMs ?? 300;
    let failAt = null;
    let until = null;
    let clickAt = null;
    let armed = false;

    function fail() {
        failAt = 0;
        until = null;
        armed = false;
    }
    function clear(now) {
        failAt = null;
        until = null;
        armed = false;
        if (Number.isFinite(now)) clickAt = now;
    }
    function yieldSeek() {
        failAt = null;
        until = null;
        armed = false;
    }
    function resolve({ now, pending }) {
        let failActive = failAt != null;
        // pending 期間不倒數；回 idle 第一格才蓋 until
        if (failActive && !pending) {
            if (!armed) { until = now + noticeMs; armed = true; }
            if (now >= until) {
                failAt = null; until = null; armed = false;
                failActive = false;
            }
        }
        if (failActive) return 'unplayable';
        if (pending) {
            if (clickAt != null && (now - clickAt) < loadingDelayMs) return null;
            return 'loading';
        }
        return null;
    }
    return { fail, clear, yieldSeek, resolve };
}
