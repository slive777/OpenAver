import test from 'node:test';
import assert from 'node:assert/strict';
import { afterAction, describeState } from '../launcher-entry-logic.js';

test('afterAction failure shows reread state not optimistic state', () => {
    const errorKey = 'settings.system.launcher_entry_err_foreign';
    assert.deepEqual(afterAction(true, { ok: false, reason: 'foreign' }, { ok: true, added: false }), { state: false, errorKey });
    assert.deepEqual(afterAction(false, { ok: false, reason: 'foreign' }, { ok: true, added: true }), { state: true, errorKey });
    assert.deepEqual(afterAction(false, { ok: false, reason: 'foreign', added: true }, null), { state: true, errorKey });
    assert.deepEqual(afterAction(false, { ok: false, reason: 'foreign' }, { ok: false }), { state: false, errorKey });
    assert.deepEqual(afterAction(false, { ok: true, added: true }, null), { state: true, errorKey: null });
});

test('describeState hides row for old shell or unsupported', () => {
    const api = { launcher_entry_state() {}, launcher_entry_add() {}, launcher_entry_remove() {} };
    assert.deepEqual(describeState({ ok: true, supported: true, added: true }, api), { visible: true, added: true });
    assert.equal(describeState({ ok: true, supported: false, added: false }, api).visible, false);
    assert.equal(describeState({ ok: false }, api).visible, false);
    assert.equal(describeState({ ok: true, supported: true }, { ...api, launcher_entry_remove: undefined }).visible, false);
});
