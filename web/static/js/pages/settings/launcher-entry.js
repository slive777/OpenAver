import { whenBridgeReady, callBridge } from '@/shared/shell-client.js';
import { hasAllMethods, describeState, afterAction } from '@/settings/launcher-entry-logic.js';

export function launcherEntry() {
    return {
        leVisible: false,
        leAdded: false,
        leBusy: false,
        leUnavailable: false,
        leError: null,

        async init() {
            const ready = await whenBridgeReady();
            const api = window.pywebview?.api;
            if (!hasAllMethods(api)) return;
            if (!ready) {
                this.leVisible = true;
                this.leUnavailable = true;
                return;
            }
            const result = describeState(await callBridge('launcher_entry_state'), api);
            this.leVisible = result.visible;
            this.leAdded = result.added;
        },

        async leToggle() {
            if (this.leBusy || this.leUnavailable) return;
            this.leBusy = true;
            this.leError = null;
            try {
                const reply = await callBridge(this.leAdded ? 'launcher_entry_remove' : 'launcher_entry_add');
                const reread = reply.ok ? null : await callBridge('launcher_entry_state');
                const result = afterAction(this.leAdded, reply, reread);
                this.leAdded = result.state;
                this.leError = result.errorKey;
            } finally {
                this.leBusy = false;
            }
        },
    };
}
