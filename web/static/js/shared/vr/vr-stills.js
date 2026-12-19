// TASK-224b-T11：劇照牆入口（鈕條件／開關／取消在飛相似片）
import { STILLS_MAX } from './vr-work.js';

export function createStills(deps) {
    const work = () => deps.getWork() || {};
    return {
        available: () => Array.isArray(work().stills) && work().stills.length > 0,
        toggle() {
            if (deps.openKind() === 'stills') {
                deps.closeWall();
                return;
            }
            if (!this.available()) return;
            deps.cancelSimilar();
            const stills = work().stills;
            deps.openWall('stills', {
                items: stills.slice(0, STILLS_MAX),
                anchor: deps.getAnchor(),
            });
        },
    };
}
