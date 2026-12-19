import { parsePartId } from './vr-tray-layout.js';

export function createActions(deps) {
    const handlers = {
        zoom: () => deps.zoomReset(),
        exit: () => deps.exit(),
        center: () => deps.recenter(),
        swap: () => deps.toggleSwap(),
        curve: () => deps.cycleCurve(),
        proj180: () => deps.toggleProjection(),
        star: () => deps.pick(),
        similar: () => deps.similar(),
        stills: () => deps.stills(),
    };
    return { run(id, now) {
        if (Object.hasOwn(handlers, id)) { handlers[id](now); return true; }
        const part = parsePartId(id);
        if (part !== null) { deps.gotoPart(part); return true; }
        const sim = /^sim:(\d+)$/.exec(id);
        if (sim) { deps.pickSimilar(Number(sim[1])); return true; }
        return false;
    } };
}
