import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
const root = new URL('../../', import.meta.url).href;
register(`data:text/javascript,${encodeURIComponent(`export function resolve(s,c,n) { return n(s.startsWith('@/showcase/') ? '${root}pages/showcase/' + s.slice(11) : s.startsWith('@/') ? '${root}' + s.slice(2) : s,c); }`)}`, import.meta.url);
globalThis.window = globalThis;
globalThis.Alpine = { store: () => ({}) };
const { stateVideos } = await import('../../pages/showcase/state-videos.js');
const { mergeState } = await import('../merge-state.js');
const { vrEntryState } = await import('../state-vr-entry.js');
test('T6-vr-toggle-keyword', () => {
  const s = mergeState(stateVideos(), vrEntryState(), { _animateFilter() {}, _reconcileHeroCard() {}, _teardownPillEditors() {} });
  s.pills = []; s.search = 'hello';
  s.vrToggleKeyword();
  assert.equal(s.vrActive(), true); assert.equal(s.search, 'hello');
  s.vrToggleKeyword(); assert.equal(s.vrActive(), false);
  s.pills = [{dim:'keyword', value:'vr'}]; assert.equal(s.vrActive(), true);
  s.vrToggleKeyword(); assert.equal(s.pills.length, 0);
  s.vrToggleKeyword(); s.clearAllFilters(); assert.equal(s.vrActive(), false);
});
test('T6-vrplay-sync-gesture', async () => {
  let calls = 0, exit;
  const s = vrEntryState({ detect: async () => true, env: { location: {protocol:'https:'}, xr: {}, isSecure:true }, loadPlayer: async () => ({playInVr: ({path, onExit}) => { assert.equal(path, 'video'); calls++; exit = onExit; }}), loadThree: async () => ({}) });
  await s.vrDetect();
  s.vrPlay('video'); assert.equal(calls, 1);
  s.vrPlay('video'); assert.equal(calls, 1);
  exit(); s.vrPlay('video'); assert.equal(calls, 2);
  for (const env of [{location:{protocol:'http:'}, isSecure:true}, {location:{protocol:'https:'}, isSecure:true, pywebview:{}}, {location:{protocol:'https:'}, isSecure:true}]) {
    let loads = 0;
    const x = vrEntryState({ env, loadPlayer: async () => { loads++; }, loadThree: async () => { loads++; } });
    await x.vrDetect(); assert.equal(loads, 0);
  }
});

test('PICK-U3 vrPlay passes onPick to applyVrPick', async () => {
  let captured;
  const picks = [];
  const s = Object.assign(
    vrEntryState({
      detect: async () => true,
      env: { location: { protocol: 'https:' }, xr: {}, isSecure: true },
      loadPlayer: async () => ({
        playInVr: (opts) => { captured = opts; },
      }),
      loadThree: async () => ({}),
    }),
    { applyVrPick: (p) => picks.push(p) },
  );
  await s.vrDetect();
  s.vrPlay('file:///m/A.mp4');
  assert.equal(typeof captured.onPick, 'function');
  captured.onPick({ path: 'file:///m/A.mp4', value: 3 });
  assert.deepEqual(picks, [{ path: 'file:///m/A.mp4', value: 3 }]);

  // 缺 applyVrPick 時 ?. 不丟
  const t = vrEntryState({
    detect: async () => true,
    env: { location: { protocol: 'https:' }, xr: {}, isSecure: true },
    loadPlayer: async () => ({
      playInVr: (opts) => { opts.onPick({ path: 'x', value: 0 }); },
    }),
    loadThree: async () => ({}),
  });
  await t.vrDetect();
  assert.doesNotThrow(() => t.vrPlay('x'));
});
