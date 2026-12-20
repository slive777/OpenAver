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
        cc: () => deps.cc(),
    };
    return { run(id, now) {
        if (Object.hasOwn(handlers, id)) { handlers[id](now); return true; }
        const part = parsePartId(id);
        if (part !== null) { deps.gotoPart(part); return true; }
        const sim = /^sim:(\d+)$/.exec(id);
        if (sim) { deps.pickSimilar(Number(sim[1])); return true; }
        const cc = /^cc:(off|\d+)$/.exec(id);
        if (cc) { deps.ccPick(cc[1] === 'off' ? 'off' : Number(cc[1])); return true; }
        return false;
    } };
}
