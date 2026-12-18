import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
const root = new URL('../../', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`export function resolve(s,c,n) { return n(s.startsWith('@/') ? '${root}' + s.slice(2) : s,c); }`)}`, import.meta.url);
const { playVideoVr } = await import('../play-video-vr.js');
test('T6-playvideo-unchanged', async () => {
  globalThis.window = globalThis;
  const opened = [], calls = [];
  window.open = (...args) => opened.push(args);
  for (const self of [{ showToast() {} }, { vrReady: () => false, showToast() {} }]) {
    window.pywebview = { api: { open_file: p => { calls.push(p); return Promise.resolve({ok:true}); } } };
    playVideoVr.call(self, 'one');
    delete window.pywebview;
    playVideoVr.call(self, 'two words');
  }
  assert.deepEqual(calls, ['one', 'one']);
  assert.deepEqual(opened, [['/api/gallery/player?path=two%20words', '_blank'], ['/api/gallery/player?path=two%20words', '_blank']]);
});
