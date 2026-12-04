export function hasAllMethods(api) {
    return ['launcher_entry_state', 'launcher_entry_add', 'launcher_entry_remove']
        .every((name) => typeof api?.[name] === 'function');
}

export function describeState(reply, api) {
    const visible = hasAllMethods(api) && reply?.ok === true && reply.supported === true;
    return { visible, added: reply?.added === true };
}

export function reasonToKey(reason) {
    const suffix = { foreign: 'foreign', write_failed: 'write', shell_unavailable: 'shell' }[reason] || 'generic';
    return `settings.system.launcher_entry_err_${suffix}`;
}

export function afterAction(prev, reply, reread) {
    if (reply?.ok) return { state: reply.added, errorKey: null };
    const state = reread?.ok ? reread.added : (typeof reply?.added === 'boolean' ? reply.added : prev);
    return { state, errorKey: reasonToKey(reply?.reason) };
}
