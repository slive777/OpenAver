import { classifyStick, createSeeker, createStickRepeater } from './vr-seek.js';

export function createInput(deps) {
    const seeker = createSeeker();
    const repeater = createStickRepeater();
    let playHeld = false, centerAt = null, centered = false, adjusting = false;
    function notice(text) {
        if (deps.isPanelVisible()) { deps.touchPanel(); return; }
        deps.flash(text);
    }
    function skip(sec, now) {
        seeker.add(sec, now, { current: deps.getCurrent() });
        const sum = seeker.preview().sum;
        notice(deps.t('showcase.vr_player.flash_seek').replace('{delta}', `${sum > 0 ? '+' : ''}${sum}`));
    }
    function tick({ pads, now, dt }) {
        const available = pads.filter(p => p?.axes && p?.buttons);
        const pad = available.find(p => classifyStick(p.axes[2] ?? 0, p.axes[3] ?? 0).x || classifyStick(p.axes[2] ?? 0, p.axes[3] ?? 0).y || p.buttons[4]?.pressed || p.buttons[5]?.pressed) ?? available[0];
        if (pad) {
        const stick = classifyStick(pad.axes[2] ?? 0, pad.axes[3] ?? 0);
            const dir = repeater.step(stick.x, now);
            if (dir) seeker.add(dir * 10, now, { current: deps.getCurrent() });
            if (stick.x) {
                seeker.touch(now);
                if (dir) {
                    const sum = seeker.preview().sum;
                    notice(deps.t('showcase.vr_player.flash_seek').replace('{delta}', `${sum > 0 ? '+' : ''}${sum}`));
                }
            }
            if (stick.y) { deps.adjust(stick.y, dt); adjusting = true; }
            else if (adjusting) { deps.finishAdjust?.(); adjusting = false; }
            const play = Boolean(pad.buttons[4]?.pressed);
            if (play && !playHeld) { const playing = deps.togglePlay(); notice(deps.t(playing === false ? 'showcase.vr_player.flash_pause' : 'showcase.vr_player.flash_play')); }
            playHeld = play;
            if (pad.buttons[5]?.pressed) {
                if (centerAt === null) centerAt = now;
                if (!centered && now - centerAt >= 500) { deps.recenter(); notice(deps.t('showcase.vr_player.flash_recentered')); centered = true; }
            } else { centerAt = null; centered = false; }
        } else { repeater.step(0, now); playHeld = false; centerAt = null; centered = false; }
        const result = seeker.poll(now, { keys: deps.getKeys(), duration: deps.getDuration() });
        if (result) deps.seekTo(result.target);
    }
    return { tick, skip };
}
