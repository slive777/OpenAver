import { _actresses, _filteredActresses, _actressesLoaded, _loadAliasMap } from '@/showcase/state-base.js';
import { findRepointIndex, mergeErrorKeyOf, splitNameSuggestions, aliasErrorKeyOf, primaryPickState, primaryErrorKeyOf } from './actress-edit-logic.js';

import { formatFetchNotice } from '@/shared/actress-fetch-notice.js';

export function stateActressEditAlias() {
    return {
        actressMergeView: null,
        actressMergeKeep: '',
        actressMergeError: '',
        _actressMergeBusy: false,
        _actressMergeGen: 0,
        actressAliases: [],
        actressAliasLoaded: false,
        actressAliasInputOpen: false,
        actressAliasDraft: '',
        actressAliasRemove: null,
        actressAliasError: null,
        _actressAliasBusy: false,
        _actressAliasGen: 0,
        actressPrimaryPickOpen: false,
        actressPrimaryChoice: '',
        actressPrimaryError: '',
        actressPrimaryResult: '',
        _actressPrimaryBusy: false,
        _actressPrimaryFilling: false,
        _actressPrimaryGen: 0,
        onActressEditOpen() { this.resetActressPrimary(); this.cancelActressMerge(); this.resetActressAliases(); this.loadActressAliases(); },
        onActressEditClose() { this.resetActressPrimary(); this.cancelActressMerge(); this.resetActressAliases(); },
        resetActressPrimary() {
            this._actressPrimaryGen++;
            this.actressPrimaryPickOpen = false;
            this.actressPrimaryChoice = '';
            this.actressPrimaryError = '';
            this.actressPrimaryResult = '';
            this._actressPrimaryBusy = false;
            this._actressPrimaryFilling = false;
        },
        actressPrimaryPickState() { return primaryPickState(this.actressAliases, this.actressAliasLoaded); },
        startActressPrimaryPick() {
            if (!this.actressPrimaryPickState().canOpen || this.actressAliasInputOpen || this.actressAliasRemove || this._actressAliasBusy || this._actressPrimaryBusy || this._actressPrimaryFilling || this._actressEditBusy || this._actressMergeBusy) return;
            this.cancelActressEditCell?.();
            this.actressPrimaryChoice = '';
            this.actressPrimaryError = '';
            this.actressPrimaryResult = '';
            this.actressPrimaryPickOpen = true;
        },
        cancelActressPrimaryPick() {
            if (this._actressPrimaryBusy) return;
            this.actressPrimaryPickOpen = false;
            this.actressPrimaryChoice = '';
            this.actressPrimaryError = '';
        },
        async confirmActressPrimary() {
            const name = this.currentLightboxActress?.name, newName = this.actressPrimaryChoice, gen = this._actressPrimaryGen;
            if (!this.actressEditOpen || !name || !this.actressPrimaryPickOpen || this._actressPrimaryBusy || !this.actressPrimaryPickState().options.includes(newName)) return;
            const current = () => this.actressEditOpen && this._actressPrimaryGen === gen && this.lightboxOpen && this.currentLightboxActress?.name === name;
            const currentNew = () => this.actressEditOpen && this._actressPrimaryGen === gen && this.lightboxOpen && this.currentLightboxActress?.name === newName;
            this._actressPrimaryBusy = true;
            this.actressPrimaryError = '';
            this.actressPrimaryResult = '';
            try {
                const response = await fetch(`/api/actresses/${encodeURIComponent(name)}/primary`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ new_primary: newName }) });
                const data = await response.json().catch(() => null);
                if (!response.ok || !data?.success) {
                    if (!current()) return;
                    const code = response.status === 404 ? 'not_found' : response.status >= 500 ? '' : data?.error;
                    if (response.status === 409 && code === 'merge_required') {
                        this.actressPrimaryPickOpen = false;
                        this.openActressMerge(data);
                        if (!this.actressMergeView) this.actressPrimaryError = primaryErrorKeyOf('');
                    } else if (code === 'not_found') {
                        this.closeActressEdit();
                        this.showToast(window.t(primaryErrorKeyOf(code)), 'error');
                    } else {
                        if (['not_an_alias', 'no_alias'].includes(code)) { this.actressPrimaryPickOpen = false; this.loadActressAliases(); }
                        this.actressPrimaryError = primaryErrorKeyOf(code);
                    }
                    return;
                }
                if (current()) {
                    this.actressAliases = data.aliases;
                    this.actressPrimaryPickOpen = false;
                    this._actressPrimaryFilling = true;
                }
                const result = await this._reloadAndRepointActress(newName, current).catch(() => 'failed');
                if (current() && result !== 'ok') {
                    this.closeActressEdit();
                    this.closeLightbox();
                    this.showToast(window.t('showcase.actress_edit.primary_filtered', { name: newName }), 'success');
                }
                if (currentNew()) this._actressPrimaryBusy = false;
                try {
                    const fill = await fetch(`/api/actresses/${encodeURIComponent(newName)}/fill-from-web`, { method: 'POST' });
                    const info = await fill.json().catch(() => null);
                    if (!currentNew()) { await this.loadActresses(); return; }
                    if (!fill.ok || !info?.success) throw new Error('fill');
                    const count = Array.isArray(info.filled) ? info.filled.length : 0;
                    if (count || info.photo_added) {
                        const refreshed = await this._reloadAndRepointActress(newName, currentNew).catch(() => 'failed');
                        if (!currentNew()) return;
                        if (refreshed !== 'ok') this.showToast(window.t('showcase.actress_edit.alias_reload_failed'), 'error');
                    }
                    this.actressPrimaryResult = info.fetch_notice ? formatFetchNotice(window.t, info.fetch_notice, newName) : count || info.photo_added ? window.t('showcase.actress_edit.primary_filled', { n: count, photo: info.photo_added ? window.t('showcase.actress_edit.primary_photo') : '' }) : window.t('showcase.actress_edit.primary_done');
                } catch (e) {
                    if (currentNew()) this.actressPrimaryResult = window.t('showcase.actress_edit.primary_fill_failed');
                    else await this.loadActresses();
                } finally { if (currentNew()) this._actressPrimaryFilling = false; }
            } catch (e) { if (current()) this.actressPrimaryError = primaryErrorKeyOf(''); }
            finally { if (current() || currentNew()) this._actressPrimaryBusy = false; }
        },
        resetActressAliases() {
            this._actressAliasGen++;
            this.actressAliases = [];
            this.actressAliasLoaded = false;
            this.actressAliasInputOpen = false;
            this.actressAliasDraft = '';
            this.actressAliasRemove = null;
            this.actressAliasError = null;
            this._actressAliasBusy = false;
        },
        async loadActressAliases() {
            const name = this.currentLightboxActress?.name, gen = this._actressAliasGen;
            const current = () => this.actressEditOpen && this._actressAliasGen === gen && this.currentLightboxActress?.name === name;
            try {
                const response = await fetch(`/api/actresses/${encodeURIComponent(name)}/aliases`);
                const data = await response.json();
                if (!current()) return;
                if (!response.ok || !Array.isArray(data?.aliases)) throw new Error('aliases');
                this.actressAliases = data.aliases;
                this.actressAliasLoaded = true;
            } catch (e) { if (current()) this.actressAliasError = { key: aliasErrorKeyOf(''), params: {} }; }
        },
        actressAliasSuggestions() { return splitNameSuggestions(this.currentLightboxActress?.name || '', this.actressAliases.map(a => a.name)); },
        startActressAliasInput() {
            if (!this.actressAliasLoaded || this._actressAliasBusy || this.actressAliasRemove || this.actressPrimaryPickOpen) return;
            this.actressAliasInputOpen = true;
            this.actressAliasError = null;
            this.$nextTick?.(() => this.$refs?.actressAliasInput?.focus());
        },
        cancelActressAliasLayer() {
            if (this._actressAliasBusy || this._actressPrimaryBusy) return true;
            if (this.actressPrimaryPickOpen) { this.cancelActressPrimaryPick(); return true; }
            if (!this.actressAliasInputOpen && !this.actressAliasRemove) return false;
            this.actressAliasInputOpen = false;
            this.actressAliasDraft = '';
            this.actressAliasRemove = null;
            this.actressAliasError = null;
            return true;
        },
        requestActressAliasRemove(alias) {
            if (this._actressAliasBusy || this.actressAliasRemove || this.actressPrimaryPickOpen) return;
            if (alias.video_count > 0) {
                this.actressAliasRemove = alias;
                this.$nextTick?.(() => this.$refs?.actressAliasCancel?.focus());
            } else this.changeActressAlias('DELETE', alias.name);
        },
        onActressAliasEnter(e) { if (!e.isComposing) this.changeActressAlias('POST', this.actressAliasDraft); },
        async changeActressAlias(method, alias) {
            const name = this.currentLightboxActress?.name, gen = this._actressAliasGen;
            if (!this.actressEditOpen || !name || this._actressAliasBusy || !this.actressAliasLoaded) return;
            const current = () => this.actressEditOpen && this._actressAliasGen === gen && this.lightboxOpen && this.currentLightboxActress?.name === name;
            this._actressAliasBusy = true;
            this.actressAliasError = null;
            try {
                const url = `/api/actresses/${encodeURIComponent(name)}/aliases` + (method === 'DELETE' ? `/${encodeURIComponent(alias)}` : '');
                const options = method === 'POST' ? { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ alias }) } : { method };
                const response = await fetch(url, options);
                const data = await response.json().catch(() => null);
                if (response.ok && Array.isArray(data?.aliases)) {
                    if (current()) {
                        this.actressAliases = data.aliases;
                        this.actressAliasInputOpen = false;
                        this.actressAliasDraft = '';
                        this.actressAliasRemove = null;
                    }
                    const result = await this._reloadAndRepointActress(name, current).catch(() => 'failed');
                    if (current() && result !== 'ok') {
                        this.closeActressEdit();
                        this.closeLightbox();
                        this.showToast(window.t(result === 'filtered' ? 'showcase.actress_edit.alias_filtered' : 'showcase.actress_edit.alias_reload_failed'), 'error');
                    }
                } else if (current()) {
                    const code = response.status === 404 ? 'not_found' : response.status >= 500 ? '' : data?.error;
                    if (response.status === 409 && code === 'merge_required') {
                        this.openActressMerge(data);
                        if (!this.actressMergeView) this.actressAliasError = { key: aliasErrorKeyOf(''), params: {} };
                    } else if (code === 'not_found') {
                        this.closeActressEdit();
                        this.showToast(window.t(aliasErrorKeyOf(code)), 'error');
                    } else this.actressAliasError = { key: aliasErrorKeyOf(code), params: { owner: data?.owner || '' } };
                }
            } catch (e) { if (current()) this.actressAliasError = { key: aliasErrorKeyOf(''), params: {} }; }
            finally { if (current()) this._actressAliasBusy = false; }
        },
        async _reloadAndRepointActress(name, current) {
            await _loadAliasMap(true);
            await this.loadActresses();
            if (!current()) return 'ok';
            if (!_actressesLoaded) return 'failed';
            if (this.actressLightboxSource === 'hero') {
                const actress = _actresses.find(a => a.name === name);
                if (!actress) return 'failed';
                this._matchedActress = actress;
                this.currentLightboxActress = actress;
                this._fetchLiveAliases(name, null);
            } else {
                const idx = findRepointIndex(_filteredActresses, name);
                if (idx < 0) return 'filtered';
                this._setActressLightboxIndex(idx);
                this.actressLightboxSource = 'grid';
                this._fetchLiveAliases(name, idx);
            }
            this.saveState?.();
            return 'ok';
        },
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
                const result = await this._reloadAndRepointActress(keep, current);
                if (!current()) return;
                if (result !== 'ok') {
                    this.closeActressEdit();
                    if (result === 'filtered' || _actressesLoaded) this.closeLightbox();
                    this.showToast(result === 'filtered' ? window.t('showcase.actress_edit.merge_filtered', { name: keep }) : window.t(mergeErrorKeyOf('')), result === 'filtered' ? 'success' : 'error');
                    return;
                }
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
