// TASK-224a-T3：按住退出計時＋提示圈進度（純邏輯，毫秒時鐘參數注入）。
export const EXIT_HOLD_MS = 1000;
export const EXIT_HINT_LINGER_MS = 1500;

/** @param {{holdMs?:number,lingerMs?:number}} [opts] */
export function createHold({ holdMs = EXIT_HOLD_MS, lingerMs = EXIT_HINT_LINGER_MS } = {}) {
    let holding = false;
    let start = 0;
    let fired = false;
    let releasedAt = null;
    let ever = false;
    return {
        step(pressed, now) {
            if (pressed) {
                if (!holding) {
                    holding = true;
                    start = now;
                    fired = false;
                    ever = true;
                }
                let justFired = false;
                if (!fired && now - start >= holdMs) {
                    fired = true;
                    justFired = true;
                }
                return {
                    fired: justFired,
                    progress: Math.min(1, (now - start) / holdMs),
                    hint: true,
                };
            }
            if (holding) {
                holding = false;
                releasedAt = now;
            }
            const hint = ever && releasedAt != null && now < releasedAt + lingerMs;
            return { fired: false, progress: 0, hint };
        },
        reset() {
            holding = false;
            start = 0;
            fired = false;
            releasedAt = null;
            ever = false;
        },
    };
}
