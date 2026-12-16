import { test } from 'node:test';
import assert from 'node:assert/strict';
import { aliasView } from '../../../shared/actress-alias-view.js';

test('test_alias_view', () => {
    assert.deepEqual(aliasView({ primary_name: '夏木りん', aliases: ['凰華りん', '夏木りん'] }, '凰華りん'), ['夏木りん']);
    assert.deepEqual(aliasView(null, 'A'), []);
});
