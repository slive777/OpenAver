// TASK-223-T5b：分集接續／邊界與 A-B 三段式（純邏輯）。
// INV-P2／INV-J2。

/** @param {{index:number,count:number}} opts */
export function onEnded({ index, count }) {
    if (index + 1 < count) return { action: 'next', index: index + 1 };
    return { action: 'stop', summon: true };
}

/** @param {number} index @param {number} count @param {number} delta */
export function step(index, count, delta) {
    const next = index + delta;
    if (next < 0 || next >= count) return index;
    return next;
}

export function createAbLoop(getSegment = () => null) {
    let a = null;
    let b = null;
    let owner;

    const clear = () => {
        a = null;
        b = null;
    };
    const sync = () => { if (a !== null && owner !== getSegment()) clear(); };

    return {
        state() { sync(); return a === null ? 'none' : b === null ? 'a' : 'ab'; },
        press(currentTime) {
            sync();
            if (a === null) {
                a = currentTime;
                owner = getSegment();
                return null;
            }
            if (b === null) {
                if (currentTime > a + 1) {
                    b = currentTime;
                    return { seekTo: a };
                }
                a = currentTime;
                return null;
            }
            clear();
            return null;
        },
        onTime(currentTime) {
            sync();
            if (b !== null && currentTime >= b) return { seekTo: a };
            return null;
        },
        onManualSeek(t) {
            sync();
            if (b !== null && t > b) clear();
        },
    };
}
