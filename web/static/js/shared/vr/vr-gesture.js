import { dirOf, beginDrag, dragMove } from './vr-view.js';
import { createJumpMark } from './vr-jump-mark.js';
import { snapToKey } from './vr-seek.js';

// Tray chrome, wall board/gaps, and stills: press must not start screen drag or toggle play.
const SWALLOWED = new Set(['tray', 'wall', 'still']);

export function createGestures(deps) {
    let x = null;
    const mark = createJumpMark();
    // 缺 canSeek＝舊呼叫端；換片等待中禁止改記號／拖進度，否則失敗回退後「剛才位置」跑掉
    const canSeek = () => deps.canSeek == null || deps.canSeek();
    function track(x) {
        if (x.kind === 'bar') {
            x.frac = deps.frac(x.i) ?? x.frac;
        } else if (x.kind === 'screen') {
            const dir = deps.dir(x.i);
            if (!dir) return;
            const result = dragMove(x.grab, dirOf(dir));
            x.moved ||= result.moved;
            if (!x.moved) return;
            deps.setView({ yaw: result.yaw, tilt: result.tilt });
        }
    }
    function cancel(i) { if (i === undefined || x?.i === i) x = null; }
    return {
        press(i, now) {
            if (x) return;
            const id = deps.hitId(i);
            if (SWALLOWED.has(id)) return;
            if ((id === 'bar' || id === 'mark') && !canSeek()) return;
            if (id === 'bar') { x = { i, kind: 'bar', frac: deps.frac(i) ?? 0, from: deps.getCurrent() }; return; }
            if (id) {
                x = { i, kind: id };
                if (id === 'mark') { const to = mark.jumpBack(deps.getCurrent()); if (to != null) deps.seekTo(to); }
                else deps.run(id, now);
                return;
            }
            const dir = deps.dir(i);
            if (dir) x = { i, kind: 'screen', moved: false, grab: beginDrag(dirOf(dir), deps.getView()) };
        },
        frame() { if (x) track(x); },
        release(i) {
            if (!x || x.i !== i) return;
            track(x);
            if (x.kind === 'bar') {
                if (!canSeek()) { x = null; return; }
                const duration = deps.getDuration();
                const to = snapToKey(deps.getKeys(), x.frac * duration, 0, duration);
                mark.commitScrub(x.from, to); deps.seekTo(to);
            }
            if (x.kind === 'screen' && !x.moved) deps.togglePlay(i);
            x = null;
        },
        cancel,
        reset() { cancel(); mark.clear(); },
        pressed: () => x && x.kind !== 'screen' ? x.kind : null,
        scrub: () => x?.kind === 'bar' ? { frac: x.frac, from: x.from } : null,
        dragging: () => x?.kind === 'screen',
        mark: () => mark.get(),
    };
}
