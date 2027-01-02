// TASK-227b-T5（CD-11）：main.js 經 init() 註冊的 beforeLeave／onBeforeUnload 離頁守衛測試。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
globalThis.document = { addEventListener() {} };  // 頂層 alpine:init 副作用的最小 stub

register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);

const { searchPage } = await import('../main.js');

const INIT_STUBS = [
  'loadAppConfig',
  'restoreState',
  'watchPendingEdits',
  'loadMakerCapsules',
  'loadRecentActressCapsule',
  'loadWishlistCount',
  '_initDragEvents',
  'setupAutoSave',
  'saveState',
  '$watch',
  '$nextTick',
];

test('[leave-guard:227b-T5] 整理中離頁先問、沒在整理不攔也不觸發原生提示', async () => {
  let handlers = null;
  window.__registerPage = (x) => { handlers = x; };
  window.addEventListener = () => {};
  window.t = (k) => k;

  let confirmReturn = false;
  let confirmCalls = 0;
  globalThis.confirm = () => {
    confirmCalls++;
    return confirmReturn;
  };

  const page = searchPage();
  for (const name of INIT_STUBS) {
    page[name] = () => {};
  }
  await page.init();

  assert.ok(handlers, 'init() 應透過 window.__registerPage 註冊 handler');

  // 整理中：confirm 回 false → beforeLeave 回 false；回 true → 回 true；onBeforeUnload 回非 null
  page.isScrapeAllProcessing = true;
  confirmReturn = false;
  confirmCalls = 0;
  assert.equal(handlers.beforeLeave('/showcase'), false, '整理中取消離頁應留在原頁');
  assert.equal(confirmCalls, 1, '整理中離頁應呼叫一次 confirm');

  confirmReturn = true;
  assert.equal(handlers.beforeLeave('/showcase'), true, '整理中確認離頁應放行');
  assert.equal(confirmCalls, 2, '整理中再次離頁應再次呼叫 confirm');
  assert.notEqual(handlers.onBeforeUnload(), null, '整理中 beforeunload 應回傳非 null');

  // 沒在整理：confirm 回 false → beforeLeave 仍回 true 且不呼叫 confirm；onBeforeUnload 回 null
  page.isScrapeAllProcessing = false;
  confirmReturn = false;
  confirmCalls = 0;
  assert.equal(handlers.beforeLeave('/showcase'), true, '沒在整理離頁應直接放行');
  assert.equal(confirmCalls, 0, '沒在整理時不得呼叫 confirm');
  assert.equal(handlers.onBeforeUnload(), null, '沒在整理時 beforeunload 應回傳 null');
});
