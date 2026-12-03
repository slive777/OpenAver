export function describeLoginState(status) {
    const state = !status?.logged_in ? 'out' : status.state === 'rejected' ? 'rejected' : 'ok';
    const labels = { out: 'settings.sources.javdb_login_state_out', ok: 'settings.sources.javdb_login_state_ok', rejected: 'settings.sources.javdb_login_state_rejected' };
    return { state, icon: state === 'out' ? 'bi-box-arrow-in-right' : 'bi-circle-fill', labelKey: labels[state] };
}

export function pickDialogMode(status) {
    const state = describeLoginState(status).state;
    return state === 'out' ? 'login' : state === 'ok' ? 'logged_in' : 'rejected';
}

export function afterSubmit(result) {
    return {
        ...result,
        password: ''
    }; 
}
