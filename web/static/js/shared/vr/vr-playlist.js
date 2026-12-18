// TASK-224a-T7：分集接續／邊界（純邏輯）。

/** @param {{index:number,count:number}} opts */
export function onEnded({ index, count }) {
    if (index + 1 < count) return { action: 'next', index: index + 1 };
    return { action: 'stop', summon: true };
}
