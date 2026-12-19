import { createSeeker, createStickRepeater } from './vr-seek.js';
import { createHold } from './vr-hold.js';
import { createStickLock, STICK_STEP, STICK_VERT } from './vr-stick.js';

export const PINCH_TAIL_MS = 150;
const THUMB_FORWARD = 1;

export function createInput(deps) {
    const seeker = createSeeker();
    const locks = [createStickLock(), createStickLock()];
    const repeaters = [createStickRepeater(), createStickRepeater()];
    const holds = [createHold(), createHold()];
    const aHeld = [false, false];
    const disarmed = [false, false];
    const latch = [Array(5).fill(false), Array(5).fill(false)];
    const pinched = [false, false], pinchEnd = [-Infinity, -Infinity];
    const bGate = [false, false];
    const hands = [null, null];
    let blocked = false;
    const lastHold = [
        { fired: false, progress: 0, hint: false },
        { fired: false, progress: 0, hint: false },
    ];

    function skip(sec, now) {
        seeker.add(sec, now, { current: deps.getCurrent() });
    }

    function armDisarmed() {
        disarmed[0] = true;
        disarmed[1] = true;
    }

    function tick({ pads, now, block = false }) {
        if (block !== blocked) {
            blocked = block;
            armDisarmed();
            if (block) {
                seeker.reset();
                repeaters[0].reset();
                repeaters[1].reset();
            }
        }
        let y = 0;
        let anyPushing = false;
        for (let i = 0; i < 2; i++) {
            const p = pads[i] ?? null;
            if (p) hands[i] = p.hand;
            const kind = p?.kind ?? 'pad';
            const rawB = kind === 'pad' && Boolean(p?.pad.buttons[5]?.pressed);
            if (!rawB) bGate[i] = false;
            const h = holds[i].step(rawB && !bGate[i], now);
            lastHold[i] = h;
            if (h.fired) deps.exit();
            const a = kind === 'pad' && Boolean(p?.pad.buttons[4]?.pressed);
            if (a && !aHeld[i]) deps.toggleTray(now);
            aHeld[i] = a;
            const pinching = kind === 'thumb' && Boolean(p?.pad.buttons[0]?.pressed);
            if (pinched[i] && !pinching) pinchEnd[i] = now;
            pinched[i] = pinching;
            const thumbMuted = pinching || now - pinchEnd[i] < PINCH_TAIL_MS;
            for (let k = 0; k < 5; k++) {
                const pressed = kind === 'thumb' && Boolean(p?.pad.buttons[k + 5]?.pressed);
                const rising = pressed && !latch[i][k];
                latch[i][k] = pressed;
                if (!rising || thumbMuted) continue;
                if (k === 4) deps.toggleTray(now);
                else if (!block && k < 2) skip(k === 0 ? -10 : 10, now);
                else if (!block) deps.zoomStep(k === 2 ? THUMB_FORWARD : -THUMB_FORWARD);
            }
            const ax = p?.pad.axes?.[2] ?? 0;
            const ay = p?.pad.axes?.[3] ?? 0;
            if (block) {
                locks[i].read(0, 0);
                repeaters[i].step(0, 0, now);
                continue;
            }
            if (disarmed[i]) {
                if (Math.abs(ax) < STICK_STEP && Math.abs(ay) < STICK_VERT) {
                    disarmed[i] = false;
                    locks[i].reset();
                } else {
                    locks[i].read(0, 0);
                    repeaters[i].step(0, 0, now);
                    continue;
                }
            }
            const locked = locks[i].read(ax, ay);
            if (locked.y !== 0 && (y === 0 || Math.abs(locked.y) > Math.abs(y))) y = locked.y;

            // 垂直鎖時 raw |ax| 仍可能 ≥0.7；水平視為 0（不算在推、不維持 held）
            const verticalLock = locked.y !== 0 || (locked.x === 0 && Math.abs(ax) >= STICK_STEP);
            const rawH = verticalLock ? 0 : Math.abs(ax);
            const effX = verticalLock ? 0 : locked.x;

            if (effX) anyPushing = true;
            const dir = repeaters[i].step(rawH, effX, now);
            if (dir) seeker.add(dir * 10, now, { current: deps.getCurrent() });
        }
        const stickHeld = repeaters[0].isHeld() || repeaters[1].isHeld();
        seeker.setPushing(anyPushing, stickHeld, now);
        const result = block ? null : seeker.poll(now, { keys: deps.getKeys(), duration: deps.getDuration() });
        if (result) deps.seekTo(result.target);
        return { y };
    }

    function hudState() {
        let exit = null;
        for (let i = 0; i < 2; i++) {
            const h = lastHold[i];
            if (!h.hint) continue;
            if (!exit || h.progress > exit.progress) {
                exit = { key: hands[i] === 'left' ? 'Y' : 'B', progress: h.progress };
            }
        }
        const { sum, want } = seeker.preview();
        const duration = deps.getDuration();
        const seekTarget = sum === 0 ? null : Math.min(duration, Math.max(0, want));
        return { exit, seekDelta: sum, seekTarget };
    }

    function rearm(i) {
        disarmed[i] = true;
        aHeld[i] = true;
        latch[i].fill(true);
        bGate[i] = true;
        holds[i].reset();
        lastHold[i] = { fired: false, progress: 0, hint: false };
        pinched[i] = false;
        pinchEnd[i] = -Infinity;
    }

    function reset() {
        seeker.reset();
        repeaters[0].reset();
        repeaters[1].reset();
        disarmed[0] = true;
        disarmed[1] = true;
    }

    return { tick, skip, hudState, reset, rearm };
}
