const keys = ['name_en', 'birth', 'height', 'cup', 'bust', 'waist', 'hip', 'hometown', 'hobby', 'nickname', 'blog_url', 'official_url'];
export const ACTRESS_EDIT_FIELDS = keys.map(key => ({ key, labelKey: `showcase.actress_edit.label_${key}`, clear: ['bust', 'waist', 'hip'].includes(key) ? null : '' }));
export function draftToPayload(field, raw) {
    const s = String(raw ?? '').trim();
    if (s === '') return field.clear;
    return field.key === 'cup' ? s.toUpperCase() : s;
}
const errors = {
    'birth:format': 'showcase.actress_edit.err_birth_format',
    'birth:date_invalid': 'showcase.actress_edit.err_date_invalid',
    'height:format': 'showcase.actress_edit.err_height_format',
    'height:range': 'showcase.actress_edit.err_height_range',
    'measurement:range': 'showcase.actress_edit.err_measurement',
    'cup:format': 'showcase.actress_edit.err_cup',
    'url:scheme': 'showcase.actress_edit.err_url',
};
export function errorKeyOf(field, reason) {
    if (['bust', 'waist', 'hip'].includes(field) && ['range', 'type'].includes(reason)) return errors['measurement:range'];
    if (['blog_url', 'official_url'].includes(field) && reason === 'scheme') return errors['url:scheme'];
    return errors[`${field}:${reason}`] || 'showcase.actress_edit.err_generic';
}

export function findRepointIndex(list, name) {
    if (!name) return -1;
    return Array.isArray(list) ? list.findIndex(a => a && a.name === name) : -1;
}
const mergeErrors = {
    alias_taken: 'showcase.actress_edit.merge_err_alias_taken',
    group_owned: 'showcase.actress_edit.merge_err_group_owned',
    invalid_alias: 'showcase.actress_edit.merge_err_invalid',
    not_found: 'showcase.actress_edit.merge_err_not_found',
};
export function mergeErrorKeyOf(error) {
    return Object.hasOwn(mergeErrors, error) ? mergeErrors[error] : 'showcase.actress_edit.merge_err_generic';
}

const NAME_SPLIT_RE = /[（）()、]/;
export function splitNameSuggestions(cardName, existing) {
    if (!/[（）()]/.test(cardName)) return [];
    return [...new Set(cardName.split(NAME_SPLIT_RE).map(n => n.trim()).filter(n => n && n !== cardName && !existing.includes(n)))];
}
const aliasErrors = {
    alias_taken: 'showcase.actress_edit.alias_err_taken',
    group_primary: 'showcase.actress_edit.alias_err_primary',
    invalid_alias: 'showcase.actress_edit.alias_err_invalid',
    not_found: 'showcase.actress_edit.alias_err_not_found',
};
export function aliasErrorKeyOf(error) {
    return Object.hasOwn(aliasErrors, error) ? aliasErrors[error] : 'showcase.actress_edit.alias_err_generic';
}

export function primaryPickState(aliases, loaded) {
    const options = [...new Set((Array.isArray(aliases) ? aliases : []).map(a => (a?.name || '').trim()).filter(Boolean))];
    return {
    canOpen: Boolean(loaded) && options.length > 0,
        options,
    };
}
const primaryErrors = {
    not_an_alias: 'showcase.actress_edit.primary_err_not_an_alias',
    no_alias: 'showcase.actress_edit.primary_err_no_alias',
    invalid_alias: 'showcase.actress_edit.primary_err_invalid_alias',
    not_found: 'showcase.actress_edit.primary_err_not_found',
};
export function primaryErrorKeyOf(code) {
    return Object.hasOwn(primaryErrors, code) ? primaryErrors[code] : 'showcase.actress_edit.primary_err_generic';
}
