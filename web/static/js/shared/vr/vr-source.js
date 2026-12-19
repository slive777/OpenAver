export function classifySource(source) {
    const profiles = source?.profiles ?? [];
    const gamepad = source?.gamepad;
    const buttons = gamepad?.buttons?.length ?? 0;
    const axes = gamepad?.axes?.length ?? 0;
    const hand = Boolean(source?.hand) || profiles.some(profile => /(^|-)hand(-|$)/.test(profile));
    const kind = hand ? (profiles.includes('oculus-hand') && buttons >= 10 ? 'thumb' : 'tap')
        : (gamepad?.mapping === 'xr-standard' && buttons >= 5 && axes >= 4 ? 'pad' : 'tap');
    return { kind, hand, thumb: kind === 'thumb', stick: axes >= 4, a: kind === 'pad', b: kind === 'pad' && buttons >= 6, gamepad: Boolean(gamepad) };
}

export const DEFAULT_SOURCE_INFO = Object.freeze({ kind: 'pad', hand: false, thumb: false, stick: true, a: true, b: true, gamepad: true });
export function createActiveSourcePicker() {
    let last = DEFAULT_SOURCE_INFO;
    return (infos, activeSlot) => {
        if (infos[activeSlot]) return (last = infos[activeSlot]);
        for (const kind of ['pad', 'thumb', 'tap']) {
            const info = infos.find(item => item?.kind === kind);
            if (info) { last = info; break; }
        }
        return last;
    };
}
export function helpSpec(info, vr) {
    const groups = [];
    if (info.stick || info.thumb) {
        groups.push([info.thumb ? 'showcase.vr_player.help_key_thumb_lr' : 'showcase.vr_player.help_key_seek', 'showcase.vr_player.help_seek']);
        groups.push([info.thumb ? 'showcase.vr_player.help_key_thumb_fb' : 'showcase.vr_player.help_key_zoom', vr ? 'showcase.vr_player.help_zoom_vr' : 'showcase.vr_player.help_zoom']);
    }
    groups.push([info.hand ? 'showcase.vr_player.help_key_pinch' : info.gamepad ? 'showcase.vr_player.help_key_trigger' : 'showcase.vr_player.help_key_tap', 'showcase.vr_player.help_pause']);
    groups.push([info.hand ? 'showcase.vr_player.help_key_pinch_drag' : 'showcase.vr_player.help_key_drag', vr ? 'showcase.vr_player.help_drag_vr' : 'showcase.vr_player.help_drag_flat']);
    if (info.a || info.thumb) groups.push([info.a ? 'showcase.vr_player.help_key_tray' : 'showcase.vr_player.help_key_thumb_tap', 'showcase.vr_player.help_tray']);
    if (info.b) groups.push(['showcase.vr_player.help_key_exit', 'showcase.vr_player.help_exit']);
    if (!info.a && !info.thumb) groups.push(['showcase.vr_player.help_key_tap_tray', 'showcase.vr_player.help_tap_tray']);
    return groups;
}
export function opensTrayOnPause(result, info) {
    return result === false && info?.kind === 'tap';
}
