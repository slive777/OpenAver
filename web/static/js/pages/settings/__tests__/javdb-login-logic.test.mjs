import test from 'node:test';
import assert from 'node:assert/strict';
import * as logic from '../javdb-login-logic.js';

test('login states describe icon, label and dialog', () => {
    for (const [status, state, icon, mode] of [
        [null, 'out', 'bi-box-arrow-in-right', 'login'],
        [{ logged_in: false }, 'out', 'bi-box-arrow-in-right', 'login'],
        [{ logged_in: true, state: null }, 'ok', 'bi-circle-fill', 'logged_in'],
        [{ logged_in: true, state: 'ok' }, 'ok', 'bi-circle-fill', 'logged_in'],
        [{ logged_in: true, state: 'disabled' }, 'disabled', 'bi-circle-fill', 'disabled'],
        [{ logged_in: true, state: 'reject' + 'ed' }, 'ok', 'bi-circle-fill', 'logged_in'],
    ]) {
        assert.deepEqual(logic.describeLoginState(status), { state, icon, labelKey: `settings.sources.javdb_login_state_${state}` });
        assert.equal(logic.pickDialogMode(status), mode);
    }
});

test('loginErrorKind distinguishes banned from other failures', () => {
    assert.equal(logic.loginErrorKind({ success: false, error: 'login_banned' }), 'banned');
    for (const result of [{ success: false, error: 'login_failed' }, null, undefined, {}]) {
        assert.equal(logic.loginErrorKind(result), 'failed');
    }
});

test('afterSubmit clears password on success and failure', () => {
    for (const success of [true, false]) assert.equal(logic.afterSubmit({ success, password: 'example' }).password, '');
});
