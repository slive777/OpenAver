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
