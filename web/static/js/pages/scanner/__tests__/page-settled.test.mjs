import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
window.t = (key) => key;
register(new URL('../../search/__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const { stateScan } = await import('../state-scan.js');

test('page-settled after both initial requests reject', async () => {
  const state = Object.assign({}, stateScan(), {
    loadStats: async () => { throw new Error('stats failed'); },
    checkMissing: async () => { throw new Error('missing failed'); },
  });
  assert.equal(typeof state.settleInitialRequests, 'function', 'pageSettled entry point missing');
  await state.settleInitialRequests();
  assert.equal(state.pageSettled, true);
});
