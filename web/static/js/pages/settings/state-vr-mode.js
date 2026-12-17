import { copyText } from '@/shared/clipboard.js';

export function describeVrStatus(status, busy = false) {
    status = status || {};
    return {
        visible: status.available === true,
        checked: !!status.enabled,
        disabled: busy || !status.can_edit,
        url: status.running && status.url ? status.url : null,
        noIpPort: !!status.running && !status.url,
        errorKey: status.enabled && !status.running && status.error
            ? (status.error === 'port_in_use' ? 'settings.vr_mode.err_port_in_use' : 'settings.vr_mode.err_failed') : null,
        canSwap: status.error === 'port_in_use' && !!status.can_edit,
    };
}

export function settingsVrMode() {
    return {
        vrStatus: null,
        vrBusy: false,
        vrError: null,
        vrCopied: false,
        get vrView() { return describeVrStatus(this.vrStatus, this.vrBusy); },
        init() { this.vrRefresh(); },
        async vrRefresh() {
            try {
                const response = await fetch('/api/vr/status');
                if (response.ok) this.vrStatus = await response.json();
            } catch (error) {
                console.error('VR status:', error);
            }
        },
        async vrChange(event) {
            const target = event.target;
            const enabled = target.checked;
            await this.vrRequest('/api/vr/mode', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) });
            target.checked = this.vrView.checked;
        },
        async vrSwap() { await this.vrRequest('/api/vr/port', { method: 'POST' }); },
        async vrRequest(url, options) {
            this.vrBusy = true;
            this.vrError = null;
            try {
                const response = await fetch(url, options);
                if (response.ok) {
                    this.vrStatus = await response.json();
                } else {
                    this.vrError = response.status === 403 ? 'settings.vr_mode.err_forbidden' : 'settings.vr_mode.err_request';
                    await this.vrRefresh();
                }
            } catch (error) {
                console.error('VR request:', error);
                this.vrError = 'settings.vr_mode.err_request';
                await this.vrRefresh();
            } finally {
                this.vrBusy = false;
            }
        },
        async vrCopy() {
            if (await copyText(this.vrView.url)) {
                this.vrCopied = true;
                setTimeout(() => { this.vrCopied = false; }, 2000);
            } else {
                this.vrError = 'settings.vr_mode.copy_failed';
            }
        },
    };
}
