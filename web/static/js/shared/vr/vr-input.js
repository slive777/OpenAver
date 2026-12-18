import { createSeeker, createStickRepeater } from './vr-seek.js';
import { createHold } from './vr-hold.js';
import { createStickLock, STICK_STEP, STICK_VERT } from './vr-stick.js';

export function createInput(deps) {
    const seeker = createSeeker();
    const locks = [createStickLock(), createStickLock()];
    const repeaters = [createStickRepeater(), createStickRepeater()];
    const holds = [createHold(), createHold()];
    const aHeld = [false, false];
    const disarmed = [false, false];
    const hands = [null, null];
    const lastHold = [
        { fired: false, progress: 0, hint: false },
        { fired: false, progress: 0, hint: false },
    ];

    function skip(sec, now) {
        seeker.add(sec, now, { current: deps.getCurrent() });
    }

    function tick({ pads, now }) {
        let y = 0;
        for (let i = 0; i < 2; i++) {
            const p = pads[i] ?? null;
            if (p) hands[i] = p.hand;
            const h = holds[i].step(Boolean(p?.pad.buttons[5]?.pressed), now);
            lastHold[i] = h;
            if (h.fired) deps.exit();
            const a = Boolean(p?.pad.buttons[4]?.pressed);
            if (a && !aHeld[i]) deps.toggleTray(now);
            aHeld[i] = a;
            const ax = p?.pad.axes?.[2] ?? 0;
            const ay = p?.pad.axes?.[3] ?? 0;
            if (disarmed[i]) {
                if (Math.abs(ax) < STICK_STEP && Math.abs(ay) < STICK_VERT) {
                    disarmed[i] = false;
                    locks[i].reset();
                } else {
                    locks[i].read(0, 0);
                    repeaters[i].step(0, now);
                    continue;
                }
            }
            const locked = locks[i].read(ax, ay);
            if (locked.y !== 0 && (y === 0 || Math.abs(locked.y) > Math.abs(y))) y = locked.y;
            const dir = repeaters[i].step(locked.x, now);
            if (dir) seeker.add(dir * 10, now, { current: deps.getCurrent() });
            if (locked.x) seeker.touch(now);
        }
        const result = seeker.poll(now, { keys: deps.getKeys(), duration: deps.getDuration() });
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

    function reset() {
        seeker.reset();
        disarmed[0] = true;
        disarmed[1] = true;
    }

    return { tick, skip, hudState, reset };
}
