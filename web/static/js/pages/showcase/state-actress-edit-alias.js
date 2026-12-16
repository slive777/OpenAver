import { _actresses, _filteredActresses, _actressesLoaded, _loadAliasMap } from '@/showcase/state-base.js';
import { findRepointIndex, mergeErrorKeyOf } from './actress-edit-logic.js';

export function stateActressEditAlias() {
    return {
        actressMergeView: null,
        actressMergeKeep: '',
        actressMergeError: '',
        _actressMergeBusy: false,
        _actressMergeGen: 0,
        onActressEditOpen() { this.cancelActressMerge(); },
        onActressEditClose() { this.cancelActressMerge(); },
        openActressMerge(payload) {
            if (!this.actressEditOpen || typeof payload?.self?.name !== 'string' || !payload.self.name.trim() || typeof payload?.other?.name !== 'string' || !payload.other.name.trim()) return;
            this.cancelActressEditCell?.();
            this._actressMergeGen++;
            this.actressMergeView = { self: payload.self, other: payload.other };
            this.actressMergeKeep = '';
            this.actressMergeError = '';
            this._actressMergeBusy = false;
            this.$nextTick?.(() => this.$refs?.actressMergeCancel?.focus());
        },
        cancelActressMerge() {
            this._actressMergeGen++;
            this.actressMergeView = null;
            this.actressMergeKeep = '';
            this.actressMergeError = '';
            this._actressMergeBusy = false;
        },
        async confirmActressMerge() {
            const view = this.actressMergeView, keep = this.actressMergeKeep, gen = this._actressMergeGen;
            if (!this.actressEditOpen || !view || this._actressMergeBusy || ![view.self.name, view.other.name].includes(keep)) return;
            const selfName = view.self.name, otherName = view.other.name;
            const current = () => this._actressMergeGen === gen && this.lightboxOpen && [selfName, otherName].includes(this.currentLightboxActress?.name);
            this._actressMergeBusy = true;
            this.actressMergeError = '';
            try {
                const response = await fetch(`/api/actresses/${encodeURIComponent(selfName)}/merge`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ other: otherName, keep }) });
                const data = await response.json().catch(() => null);
                if (!response.ok || !data?.success) {
                    const code = response.status === 404 ? 'not_found' : response.status >= 500 ? '' : data?.error;
                    if (code === 'not_found') {
                        await _loadAliasMap(true);
                        await this.loadActresses();
                        if (current()) {
                            this.closeActressEdit();
                            this.showToast(window.t(mergeErrorKeyOf(code)), 'error');
                        }
                    } else if (current()) this.actressMergeError = { key: mergeErrorKeyOf(code), params: { owner: data?.owner || '' } };
                    return;
                }
                await _loadAliasMap(true);
                await this.loadActresses();
                if (!current()) return;
                if (!_actressesLoaded) {
                    this.closeActressEdit();
                    this.showToast(window.t(mergeErrorKeyOf('')), 'error');
                    return;
                }
                if (this.actressLightboxSource === 'hero') {
                    const actress = _actresses.find(a => a.name === keep);
                    if (!actress) {
                        this.closeActressEdit();
                        this.closeLightbox();
                        this.showToast(window.t(mergeErrorKeyOf('')), 'error');
                        return;
                    }
                    this._matchedActress = actress;
                    this.currentLightboxActress = actress;
                    this._fetchLiveAliases(keep, null);
                } else {
                    const idx = findRepointIndex(_filteredActresses, keep);
                    if (idx < 0) {
                        this.closeActressEdit();
                        this.closeLightbox();
                        this.showToast(window.t('showcase.actress_edit.merge_filtered', { name: keep }), 'success');
                        return;
                    }
                    this._setActressLightboxIndex(idx);
                    this.actressLightboxSource = 'grid';
                    this._fetchLiveAliases(keep, idx);
                }
                this.saveState?.();
                this.closeActressEdit();
                this.showToast(window.t('showcase.actress_edit.merge_success', { name: keep }), 'success');
            } catch (e) {
                if (current()) this.actressMergeError = { key: mergeErrorKeyOf(''), params: {} };
            } finally {
                if (current()) this._actressMergeBusy = false;
            }
        },
    };
}
