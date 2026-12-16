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
