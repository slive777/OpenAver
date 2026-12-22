// TASK-198b-T6: work-versions.js 純函式（一部作品多版本：篩選挑版本、排序、刷新分流與整部替換）。
// 直接相對 import，零 window。fixture 一律經 normalizeWorkItem 產生（餵後端形狀）。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
    normalizeWorkItem, versionsOf, pickDisplayVersion, sortSource, workMtime, refreshRoute, applyWorkUpdate, applyVersionRemoval, versionCapsules, sameNumber,
} from '../work-versions.js';

const ver = (path, o) => ({ path, title: 'T-' + path, mtime: 0, resolution_tier: 'FHD', cover_url: '/c?p=' + path, ...o });
// 後端形狀：頂層 ＝ 預設版本 ＋ versions[]（各版本是獨立 dict）
const work = (list) => normalizeWorkItem({ ...list[0], versions: list.map((v) => ({ ...v })) });
const paths = (w) => versionsOf(w).map((v) => v.path);

test('pickDisplayVersion: 任一版本符合就挑那一版（非預設也行）、沒條件取預設、單版本不變', () => {
    const W = work([ver('A-C.mkv'), ver('A.mp4', { resolution_tier: '4K', _imgLoaded: true }), ver('A-LTX.mkv')]);
    const [a, b, c] = versionsOf(W);
    assert.equal(W, a);
    assert.deepEqual(paths(W), ['A-C.mkv', 'A.mp4', 'A-LTX.mkv']);
    // 共用同一個 _versions、不可列舉（JSON.stringify 不會因循環丟例外）、已有的初值不被覆蓋
    assert.ok(versionsOf(b) === versionsOf(a) && versionsOf(c) === versionsOf(a));
    assert.ok(![a, b, c].some((v) => Object.keys(v).includes('_versions')));
    assert.doesNotThrow(() => JSON.stringify([a, b, c]));
    assert.deepEqual([a._imgLoaded, b._imgLoaded, c._coverRequested], [false, true, false]);

    assert.ok(pickDisplayVersion(W, (v) => v.resolution_tier === '4K') === b);
    assert.ok(pickDisplayVersion(W, (v) => v.path.includes('LTX')) === c);
    assert.ok(pickDisplayVersion(W, null) === a);
    assert.equal(pickDisplayVersion(W, (v) => v.resolution_tier === '8K'), null);

    // 單版本：versions: []、缺 versions、從沒 normalize 的純物件（現有 wiring 測試的假資料）
    const plain = ver('S.mp4');
    const singles = [normalizeWorkItem({ ...ver('S1.mp4'), versions: [] }), normalizeWorkItem(ver('S2.mp4')), plain];
    for (const s of singles) {
        assert.ok(versionsOf(s).length === 1 && versionsOf(s)[0] === s);
        assert.ok(pickDisplayVersion(s, null) === s && pickDisplayVersion(s, () => true) === s);
        assert.equal(pickDisplayVersion(s, () => false), null);
        assert.ok(sortSource(s) === s);
    }
});

test('workMtime: 加入時間取各版本最新、其餘排序鍵取預設版本、單版本與今天相同', () => {
    // 最新 mtime 在索引 2；預設（索引 0）比索引 1 還舊 → 只取預設、或取 [1] 的實作都過不了
    const W = work([ver('A-C.mkv', { mtime: 100, title: 'default' }), ver('A.mp4', { mtime: 200 }), ver('A-LTX.mkv', { mtime: 900 })]);
    const S = work([ver('S.mp4', { mtime: 500 })]);
    assert.equal(workMtime(W), 900);
    assert.equal(sortSource(W).title, 'default');
    assert.ok(sortSource(W) === versionsOf(W)[0]);
    assert.deepEqual([S, W].sort((x, y) => workMtime(y) - workMtime(x)).map((v) => v.path), ['A-C.mkv', 'S.mp4']);
    assert.deepEqual([workMtime({ mtime: 50 }), workMtime({}), workMtime(S)], [50, 0, 500]);
});

test('applyWorkUpdate + refreshRoute: 同一部作品每個版本整批換新、離開作品時整牆重載', () => {
    const mk = () => work([ver('A-C.mkv'), ver('A.mp4'), ver('A-LTX.mkv')]);
    const W = mk();
    const olds = versionsOf(W).slice();
    const reply = (order, o) => ({
        ...ver(order[0], o), versions: order.map((p) => ver(p, { title: 'NEW-' + p, cover_url: '/c?p=' + p + '&t=1', ...o })),
    });

    // 路由：集合相同（含順序不同）→ patch；多／少／換／重刮改番號離開 → reload；單版本回應取頂層 path
    assert.equal(refreshRoute(W, reply(['A-LTX.mkv', 'A-C.mkv', 'A.mp4'])), 'patch');
    assert.equal(refreshRoute(W, reply(['A-C.mkv', 'A.mp4', 'A-LTX.mkv', 'D.mkv'])), 'reload');
    assert.equal(refreshRoute(W, reply(['A-C.mkv', 'A.mp4'])), 'reload');
    assert.equal(refreshRoute(W, reply(['A-C.mkv', 'A.mp4', 'D.mkv'])), 'reload');
    assert.equal(refreshRoute(W, reply(['A-LTX.mkv'])), 'reload');
    assert.equal(refreshRoute(W, { path: 'A-LTX.mkv', versions: [] }), 'reload');
    assert.equal(refreshRoute(ver('S.mp4'), { path: 'S.mp4', versions: [] }), 'patch');

    // 整部替換：write 對每個原物件恰一次、呼叫當下原物件還是舊值（Proxy 寫入才會觸發重繪）
    const seen = [];
    const write = (target, patch) => { seen.push([target.path, target.title, patch.title]); Object.assign(target, patch); };
    const { defaultDict, byPath } = applyWorkUpdate(W, reply(['A-LTX.mkv', 'A-C.mkv', 'A.mp4']), write);
    assert.deepEqual(seen.map((s) => s[0]).sort(), ['A-C.mkv', 'A-LTX.mkv', 'A.mp4']);
    assert.ok(seen.every(([p, oldTitle, newTitle]) => oldTitle === 'T-' + p && newTitle === 'NEW-' + p));
    assert.ok(olds.every((o) => byPath[o.path] === o));                  // 身分保留
    assert.ok(olds.every((o) => o.title === 'NEW-' + o.path && o._imgLoaded === false));
    assert.ok(defaultDict === olds[2] && versionsOf(olds[0])[0] === olds[2]);   // 預設版本換成回應第一個
    assert.ok(olds.every((o) => versionsOf(o) === versionsOf(olds[0]) && !Object.keys(o).includes('_versions')));
    assert.doesNotThrow(() => JSON.stringify(olds));

    // 預設 write（Object.assign）、單版本且原本沒有 _versions；回應有不屬於這部作品的 path → throw
    const plain = ver('S.mp4', { _imgLoaded: true });
    applyWorkUpdate(plain, { path: 'S.mp4', title: 'N', cover_url: '/c?p=S&t=1', versions: [] });
    assert.deepEqual([plain.title, plain._imgLoaded, Object.keys(plain).includes('_versions')], ['N', false, false]);
    assert.doesNotThrow(() => JSON.stringify(plain));
    const calls = [];
    assert.throws(() => applyWorkUpdate(mk(), reply(['A-C.mkv', 'D.mkv']), (t) => calls.push(t)));
    assert.equal(calls.length, 0);
});

// 膠囊文字：kindName 用 manifest 映射（非 identity）、t 查無 key 回 [key]（模擬 window.t）
const KIND = { subtitle: '中字', cracked: 'AI', ltx: 'LTX', leaked: 'LEAK' };
const kindName = (id) => KIND[id] ?? id;
const t = (k) => ({ 'showcase.lightbox.version_original': '原版' })[k] ?? '[' + k + ']';
const fmt = (b) => (b / 1e9).toFixed(1) + ' GB';
const caps = (list) => versionCapsules(work(list), kindName, t, fmt);

test('versionCapsules 類型文字: 看得出哪顆是 4K、哪顆是中字、哪顆是 LTX；單版本沒有膠囊', () => {
    assert.deepEqual(caps([
        ver('A-C.mkv', { version_kinds: ['subtitle'] }),
        ver('A.mp4', { resolution_tier: '4K', version_kinds: [] }),
        ver('A-LTX.mkv', { version_kinds: ['ltx'] }),
    ]), ['FHD 中字', '4K 原版', 'FHD LTX']);
    // 多個類型照陣列序串接不重排；缺等級只寫類型（無前導空白）
    assert.deepEqual(caps([
        ver('B1.mkv', { version_kinds: ['subtitle', 'ltx'] }),
        ver('B2.mkv', { resolution_tier: null, version_kinds: ['leaked'] }),
    ]), ['FHD 中字 LTX', 'LEAK']);
    // 單版本：versions: []、缺 versions 鍵、從沒 normalize 的純物件
    const singles = [normalizeWorkItem({ ...ver('S1.mp4'), versions: [] }), normalizeWorkItem(ver('S2.mp4')), ver('S3.mp4')];
    for (const s of singles) assert.deepEqual(versionCapsules(s, kindName, t, fmt), []);
});

test('versionCapsules 同名補大小: 同名的靠大小分得出來、不同名的不多補', () => {
    assert.deepEqual(caps([
        ver('C1.mp4', { version_kinds: [], size: 5.8e9 }),
        ver('C2.mp4', { version_kinds: [], size: 2.2e9 }),
        ver('C3.mp4', { resolution_tier: '4K', version_kinds: ['subtitle'], size: 9e9 }),
    ]), ['FHD 原版 5.8 GB', 'FHD 原版 2.2 GB', '4K 中字']);
    // size 缺／0 不 throw
    assert.doesNotThrow(() => caps([ver('D1.mp4', { version_kinds: [] }), ver('D2.mp4', { version_kinds: [], size: 0 })]));
});

test('sameNumber: 番號大小寫／前後空白不同也算同一部、不同號或空值不算', () => {
    assert.equal(sameNumber('abc-123', 'ABC-123'), true);   // NFO 小寫 vs 相似結果大寫
    assert.equal(sameNumber('ABC-123', 'abc-123'), true);
    assert.equal(sameNumber('  xyz-9 ', 'XYZ-9'), true);    // 前後空白
    assert.equal(sameNumber('XYZ-9', 'XYZ-9'), true);       // 完全相同
    assert.equal(sameNumber('ABC-123', 'ABC-124'), false);  // 找不到
    for (const empty of ['', '   ', null, undefined]) {
        assert.equal(sameNumber(empty, 'ABC-123'), false);
        assert.equal(sameNumber('ABC-123', empty), false);
        assert.equal(sameNumber(empty, empty), false);       // 空 number 不得互相命中
    }
    // 查找語意：牆上同號取第一個（find 順序不變）
    const list = [{ number: 'XYZ-9' }, { number: 'abc-123', path: 'a' }, { number: 'ABC-123', path: 'b' }];
    assert.equal(list.find((v) => sameNumber(v.number, 'ABC-123')).path, 'a');
});

test('refreshRoute: 成員指紋（part_tokens>=2 才比對 member_sig）決定合併／拆開／換成員走 reload', () => {
    const merged = (p, sig, tokens = ['part1', 'part2']) => ver(p, { part_tokens: tokens, member_sig: sig });
    const cases = [
        ['合併', work([ver('p1.mp4'), ver('p2.mp4')]), { ...merged('p1.mp4', 'sig1'), versions: [] }, 'reload'],
        ['拆開', normalizeWorkItem({ ...merged('p1.mp4', 'sig1'), versions: [] }), { ...ver('p1.mp4', { part_tokens: [] }), versions: [] }, 'reload'],
        ['同 path 換成員', normalizeWorkItem({ ...merged('p1.mp4', 'sig1'), versions: [] }), { ...merged('p1.mp4', 'sig2'), versions: [] }, 'reload'],
        ['單檔殘留舊 member_sig', normalizeWorkItem({ ...ver('s.mp4', { part_tokens: [], member_sig: 'stale' }), versions: [] }), { ...ver('s.mp4', { part_tokens: [] }), versions: [] }, 'patch'],
        ['完全沒變', normalizeWorkItem({ ...merged('p1.mp4', 'sig1'), versions: [] }), { ...merged('p1.mp4', 'sig1'), versions: [] }, 'patch'],
    ];
    for (const [label, oldWork, incoming, expected] of cases) {
        assert.equal(refreshRoute(oldWork, incoming), expected, label);
    }
});

test('T3-226a 網址沒變的版本刷新後仍是已載入', () => {
    const W = work([
        ver('A-1.mkv', { cover_url: '/c?p=A-1.mkv', _imgLoaded: true }),
        ver('A-2.mkv', { cover_url: '/c?p=A-2.mkv', _imgLoaded: true }),
        ver('A-3.mkv', { cover_url: '/c?p=A-3.mkv', _imgLoaded: true }),
    ]);
    const reply = {
        ...ver('A-1.mkv', { cover_url: '/c?p=A-1.mkv' }),
        versions: [
            ver('A-1.mkv', { cover_url: '/c?p=A-1.mkv' }),
            ver('A-2.mkv', { cover_url: '/c?p=A-2.mkv&t=1' }),
        ],
    };
    const { byPath } = applyVersionRemoval(W, 'A-3.mkv', reply);
    assert.equal(byPath['A-1.mkv']._imgLoaded, true);
    assert.equal(byPath['A-2.mkv']._imgLoaded, false);
});
