import { describeLoginState, pickDialogMode, afterSubmit, loginErrorKind } from './javdb-login-logic.js';

async function jlRequest(path, body) {
    try {
        const response = await fetch('/api/settings/javdb/' + path, body === undefined ? undefined : {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        });
        return response.ok ? await response.json() : null;
    } catch {
        return null;
    }
}

export function javdbLogin() {
    return {
        jlOpen: false,
        jlStatus: null,
        jlUsername: '',
        jlPassword: '',
        jlError: '',
        jlBusy: false,
        async init() { await this.jlRefresh(); },
        async jlRefresh() {
            const status = await jlRequest('status');
            if (status === null) { console.warn('[javdb-login] status request failed'); return; }
            this.jlStatus = status;
            if (!this.jlOpen) this.jlUsername = status.username || '';
        },
        jlDescription() { return describeLoginState(this.jlStatus); },
        jlLabel() { return window.t(this.jlDescription().labelKey); },
        jlMode() { return pickDialogMode(this.jlStatus); },
        async jlToggle() {
            if (this.jlOpen) { this.jlClose(); return; }
            this.jlOpen = true;
            this.jlError = '';
            await this.jlRefresh();
        },
        jlClose() { this.jlOpen = false; this.jlPassword = ''; },
        async jlSubmit() {
            if (this.jlBusy) return;
            this.jlBusy = true;
            this.jlError = '';
            const request = jlRequest('login', { username: this.jlUsername, password: this.jlPassword });
            this.jlPassword = afterSubmit({}).password;
            try {
                const result = await request;
                if (result?.success) this.jlStatus = result;
                else this.jlError = loginErrorKind(result);
            } finally { this.jlBusy = false; }
        },
        async jlLogout() {
            if (this.jlBusy) return;
            this.jlBusy = true;
            try {
                const result = await jlRequest('logout', {});
                if (result?.success) { this.jlStatus = result; this.jlUsername = ''; this.jlPassword = ''; this.jlError = ''; }
            } finally { this.jlBusy = false; }
        },
    };
}
