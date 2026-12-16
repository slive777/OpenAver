import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { ACTRESS_EDIT_FIELDS, draftToPayload, errorKeyOf, findRepointIndex, splitNameSuggestions, primaryPickState } from '../actress-edit-logic.js';

test('test_actress_edit_logic_contract', () => {
    const field = key => ACTRESS_EDIT_FIELDS.find(f => f.key === key);
    assert.equal(draftToPayload(field('bust'), '  '), null);
    assert.equal(draftToPayload(field('name_en'), ' '), '');
    assert.equal(draftToPayload(field('cup'), ' b '), 'B');
    assert.equal(draftToPayload(field('height'), ' 999 '), '999');
    const pairs = [['birth','format'], ['birth','date_invalid'], ['height','format'], ['height','range'], ['bust','range'], ['cup','format'], ['blog_url','scheme']];
    const keys = pairs.map(([f, r]) => errorKeyOf(f, r));
    assert.equal(new Set(keys).size, 7);
    const locale = JSON.parse(readFileSync(new URL('../../../../../../locales/zh_TW.json', import.meta.url)));
    for (const key of keys) assert.ok(key.split('.').reduce((o, k) => o?.[k], locale));
    assert.equal(errorKeyOf('waist', 'type'), errorKeyOf('bust', 'range'));
    assert.equal(errorKeyOf('hip', 'range'), errorKeyOf('bust', 'range'));
    assert.equal(errorKeyOf('official_url', 'scheme'), errorKeyOf('blog_url', 'scheme'));
    assert.equal(errorKeyOf('other', 'other'), 'showcase.actress_edit.err_generic');
});

test('test_find_repoint_index', () => {
    const list = [{ name: 'A' }, { name: 'B' }];
    assert.equal(findRepointIndex(list, 'B'), 1);
    assert.equal(findRepointIndex(list, 'C'), -1);
    assert.equal(findRepointIndex(list, ''), -1);
    assert.equal(findRepointIndex(null, 'A'), -1);
});

test('test_split_name_suggestions', () => {
    assert.deepEqual(splitNameSuggestions('Rio（柚木ティナ）', []), ['Rio', '柚木ティナ']);
    assert.deepEqual(splitNameSuggestions('Rio(柚木ティナ)', ['Rio']), ['柚木ティナ']);
    assert.deepEqual(splitNameSuggestions('Rio', []), []);
});

test('test_primary_pick_state', () => {
    assert.deepEqual(primaryPickState([], true), { canOpen: false, options: [] });
    const aliases = [{ name: ' Rio ' }, { name: '' }, { name: 'Rio' }, { name: '柚木ティナ' }];
    assert.deepEqual(primaryPickState(aliases, false), { canOpen: false, options: ['Rio', '柚木ティナ'] });
    assert.deepEqual(primaryPickState(aliases, true), { canOpen: true, options: ['Rio', '柚木ティナ'] });
});
