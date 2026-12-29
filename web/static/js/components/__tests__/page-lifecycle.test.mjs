import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.location = { href: '' };
window.t = (k) => k;

const listeners = new Map();
window.addEventListener = (type, fn) => {
  if (!listeners.has(type)) listeners.set(type, []);
  listeners.get(type).push(fn);
};

register(
  new URL('../../pages/search/__tests__/alias-loader.mjs', import.meta.url),
  import.meta.url,
);

const { registerPage, leavePage } = await import('../page-lifecycle.js');
const { stateUI } = await import('../../pages/settings/state-ui.js');

function dispatchPageshow(persisted = true) {
  for (const fn of listeners.get('pageshow') || []) {
    fn({ persisted });
  }
}

test('restored page asks before leaving again', () => {
  let allowLeave = true;
  let cleanupCount = 0;

  registerPage({
    beforeLeave: () => allowLeave,
    cleanup: () => {
      cleanupCount += 1;
    },
  });

  // Round 1: leave succeeds and runs cleanup
  assert.equal(leavePage('/a'), true);
  assert.equal(cleanupCount, 1);

  // Restored from bfcache: beforeLeave must be active again
  dispatchPageshow(true);
  allowLeave = false;
  assert.equal(window.__leavePage('/b'), false);

  // Round 2: leave succeeds and runs cleanup a second time
  allowLeave = true;
  assert.equal(window.__leavePage('/b'), true);
  assert.equal(cleanupCount, 2);

  // Restored again: still asks before leaving
  dispatchPageshow(true);
  allowLeave = false;
  assert.equal(window.__leavePage('/c'), false);
});

test('discard then back still counts as unsaved', () => {
  const vm = stateUI();
  vm.form = { a: 'changed' };
  vm.savedState = JSON.stringify({ a: 'original' });
  vm.pendingNavigationUrl = '/first';
  vm.dirtyCheckModalOpen = true;
  Object.defineProperty(vm, 'isDirty', {
    get() {
      return this.savedState !== null && JSON.stringify(this.form) !== this.savedState;
    },
    configurable: true,
  });

  registerPage({
    beforeLeave(href) {
      if (!vm.isDirty) return true;
      vm.pendingNavigationUrl = href;
      vm.dirtyCheckModalOpen = true;
      return false;
    },
    onBeforeUnload() {
      return vm.isDirty ? 'unsaved' : null;
    },
    cleanup() {},
  });

  globalThis.location.href = '';
  vm.dirtyCheckDiscard();

  assert.equal(globalThis.location.href, '/first');
  assert.equal(vm.dirtyCheckModalOpen, false);
  assert.equal(vm.isDirty, true);

  dispatchPageshow(true);
  assert.equal(window.__leavePage('/second'), false);
  assert.equal(vm.pendingNavigationUrl, '/second');
  assert.equal(vm.dirtyCheckModalOpen, true);
});
