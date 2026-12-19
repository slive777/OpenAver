// TASK-224b-T6b／T7：換片 notice 狀態（純邏輯）

export const NOTICE_MS = 4000;

export function createNotice(opts = {}) {
    const noticeMs = opts.noticeMs ?? NOTICE_MS;
    const loadingDelayMs = opts.loadingDelayMs ?? 300;
    let failAt = null;
    let failKind = null;
    let until = null;
    let clickAt = null;
    let armed = false;

    function fail(kind = 'unplayable') {
        // unplayable 生效中 pick_failed 無效；unplayable 覆蓋 pick_failed 並重計時
        if (failAt != null && failKind === 'unplayable' && kind === 'pick_failed') return;
        failAt = 0;
        failKind = kind;
        until = null;
        armed = false;
    }
    function clear(now) {
        failAt = null;
        failKind = null;
        until = null;
        armed = false;
        if (Number.isFinite(now)) clickAt = now;
    }
    function yieldSeek() {
        failAt = null;
        failKind = null;
        until = null;
        armed = false;
    }
    function resolve({ now, pending }) {
        let failActive = failAt != null;
        // pending 期間不倒數；回 idle 第一格才蓋 until
        if (failActive && !pending) {
            if (!armed) { until = now + noticeMs; armed = true; }
            if (now >= until) {
                failAt = null; failKind = null; until = null; armed = false;
                failActive = false;
            }
        }
        if (failActive) return failKind;
        if (pending) {
            if (clickAt != null && (now - clickAt) < loadingDelayMs) return null;
            return 'loading';
        }
        return null;
    }
    return { fail, clear, yieldSeek, resolve };
}
