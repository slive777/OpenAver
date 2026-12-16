import { ACTRESS_EDIT_FIELDS, draftToPayload, errorKeyOf } from './actress-edit-logic.js';
import { ACTRESS_TEXT_FIELDS } from '../../shared/actress-sync.js';

export function stateActressEdit() {
    return {
        actressEditOpen: false,
        actressEditDraft: '',
        actressEditError: '',
        _actressEditCell: '',
        _actressEditBusy: false,
        _actressEditGen: 0,
        actressEditFields() { return ACTRESS_EDIT_FIELDS; },
        actressEditValue(key) { return String(this.currentLightboxActress?.[key] ?? ''); },
        openActressEdit() {
            if (!this.currentLightboxActress?.is_favorite || this._navBlockedByFocalEdit?.()) return;
            this._actressEditGen++;
            this.actressEditOpen = true;
            this.onActressEditOpen?.();
        },
        dismissActressEdit() {
            if (this._actressAliasBusy || this._actressPrimaryBusy || this._actressMergeBusy || this._actressEditBusy) return;
            this.closeActressEdit();
        },
        closeActressEdit() {
            if (!this.actressEditOpen) return;
            this._actressEditGen++;
            this.actressEditOpen = false;
            this._actressEditBusy = false;
            this.cancelActressEditCell();
            this.onActressEditClose?.();
        },
        startActressEditCell(key) {
            if (!this.actressEditOpen || this._actressEditCell || this._actressEditBusy || !ACTRESS_EDIT_FIELDS.some(f => f.key === key)) return;
            this._actressEditCell = key;
            this.actressEditDraft = this.actressEditValue(key);
            this.actressEditError = '';
            this.$nextTick?.(() => this.$refs?.actressEditInput?.focus());
        },
        cancelActressEditCell() {
            this._actressEditCell = '';
            this.actressEditDraft = '';
            this.actressEditError = '';
        },
        async confirmActressEditCell() {
            const field = ACTRESS_EDIT_FIELDS.find(f => f.key === this._actressEditCell);
            if (!this.actressEditOpen || this._actressEditBusy || !field) return;
            const name = this.currentLightboxActress?.name, gen = this._actressEditGen;
            if (!name) return;
            const value = draftToPayload(field, this.actressEditDraft);
            if (this.actressEditDraft.trim() === this.actressEditValue(field.key).trim()) { this.cancelActressEditCell(); return; }
            this._actressEditBusy = true;
            const current = () => this.actressEditOpen && this._actressEditGen === gen && this.currentLightboxActress?.name === name;
            try {
                const response = await fetch(`/api/actresses/${encodeURIComponent(name)}/fields`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ [field.key]: value }) });
                const data = await response.json().catch(() => null);
                if (response.ok && data?.success && data.actress) {
                    const picked = Object.fromEntries(ACTRESS_TEXT_FIELDS.filter(k => k in data.actress).map(k => [k, data.actress[k]]));
                    this._syncActressesArray(name, picked);
                    this._refreshCardActorAges?.();
                    this._refreshActressDerived?.();
                    this.applyActressFilterAndSort();
                    if (current()) this.cancelActressEditCell();
                } else if (current() && response.status === 404) {
                    this.showToast(window.t('showcase.actress_edit.not_found'), 'error');
                    this.closeActressEdit();
                } else if (current()) {
                    this.actressEditError = response.status === 400 && data?.error === 'invalid_field' ? errorKeyOf(data.field, data.reason) : 'showcase.actress_edit.err_generic';
                }
            } catch (e) {
                if (current()) this.actressEditError = 'showcase.actress_edit.err_generic';
            } finally {
                if (current()) this._actressEditBusy = false;
            }
        },
        onActressEditEnter(e) { if (!e.isComposing) this.confirmActressEditCell(); },
    };
}
