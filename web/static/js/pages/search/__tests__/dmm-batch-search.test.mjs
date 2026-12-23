// TASK-227b-T3b: searchAll 批次預查 DMM（CD-6 四個場景）

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { searchStateBase } from '../state/base.js';
import { searchStateBatch } from '../state/batch.js';
import { searchStateFileList } from '../state/file-list.js';

globalThis.window = globalThis;
globalThis.window.t = (k) => k;

const makeDeferred = () => {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
};

const waitFor = async (cond, maxTicks = 50) => {
  for (let i = 0; i < maxTicks; i++) {
    if (cond()) return true;
    await new Promise((r) => setTimeout(r, 0));
  }
  return cond();
};

const makeFile = (num, path) => ({
  path: path ?? `/v/${num}.mp4`,
  number: num,
  searched: false,
  searchResults: [],
  has_nfo: false,
  skipReason: '',
});

const makeCard = (number, title = `Title ${number}`) => ({
  number,
  title,
  cover: `https://example.invalid/${number}.jpg`,
});

const makeState = (fileList, overrides = {}) => {
  const _abortControllers = {};
  const state = {
    ...searchStateBatch(),
    ...searchStateFileList(),
    batchState: searchStateBase().batchState,
    fileList,
    listMode: 'file',
    currentFileIndex: 0,
    _abortControllers,
    _connections: new Set(),
    _getAbortSignal(key) {
      if (this._abortControllers[key]) this._abortControllers[key].abort();
      this._abortControllers[key] = new AbortController();
      return this._abortControllers[key].signal;
    },
    _clearAbort(key, signal) {
      if (!signal || (this._abortControllers[key] && this._abortControllers[key].signal === signal)) {
        delete this._abortControllers[key];
      }
    },
    _trackConnection(conn) {
      this._connections.add(conn);
      return conn;
    },
    _untrackConnection(conn) {
      this._connections.delete(conn);
    },
    switchToFile() {},
    _resetCoverState() {},
    showToast() {},
    ...overrides,
  };
  return state;
};

const resetBatchLikeSetFileList = (state) => {
  const b = state.batchState;
  Object.assign(b, {
    isProcessing: false,
    isPaused: false,
    total: 0,
    processed: 0,
    success: 0,
    failed: 0,
    activePaths: [],
  });
  b.runId++;
  state._abortControllers?.dmmBatch?.abort();
};

const withStubbedFetch = async (fn, impl) => {
  const origFetch = globalThis.fetch;
  globalThis.fetch = impl;
  try {
    return await fn();
  } finally {
    globalThis.fetch = origFetch;
  }
};

test('dmm-batch: stale response never lands on a file', { timeout: 5000 }, async () => {
  // 子場景 A：回應前換清單 → 舊物件與新清單都沒被寫、不再發任何查詢
  {
    const oldList = [makeFile('OLD-001', '/v/OLD-001.mp4'), makeFile('OLD-002', '/v/OLD-002.mp4')];
    const newList = [makeFile('NEW-001', '/v/NEW-001.mp4')];
    const deferred = makeDeferred();
    const batchCalls = [];
    const bgCalls = [];
    let resolved = false;

    const state = makeState(oldList, {
      _searchFileBackground: async (file, dmm) => {
        bgCalls.push({ path: file.path, number: file.number, dmm });
        file.searched = true;
      },
    });

    await withStubbedFetch(async () => {
      const run = state.searchAll();
      await waitFor(() => batchCalls.length > 0);
      assert.equal(batchCalls.length, 1, '批次端點必須被呼叫');
      assert.equal(resolved, false, '回應尚未 resolve');
      assert.equal(bgCalls.length, 0, '回應前不得發起逐部查詢');

      // 換清單（照 setFileList 重置＋runId++＋abort dmmBatch＋換 fileList）
      resetBatchLikeSetFileList(state);
      state.fileList = newList;
      state.currentFileIndex = 0;

      resolved = true;
      deferred.resolve({
        ok: true,
        json: async () => ({
          results: {
            'OLD-001': { status: 'hit', data: makeCard('OLD-001') },
            'OLD-002': { status: 'hit', data: makeCard('OLD-002') },
          },
        }),
      });
      await run;
    }, async (url, opts) => {
      batchCalls.push({ url, body: JSON.parse(opts.body) });
      return deferred.promise;
    });

    assert.equal(oldList[0].searched, false, '舊清單檔不得被寫入');
    assert.equal(oldList[0].searchResults.length, 0);
    assert.equal(oldList[1].searched, false, '舊清單檔不得被寫入');
    assert.equal(newList[0].searched, false, '新清單檔不得被寫入');
    assert.equal(bgCalls.length, 0, '換清單後不得再發任何逐部查詢');
  }

  // 子場景 B：回應前改了某檔番號／某檔已被查 → 不被批次結果蓋掉、改番號者不帶 dmm
  {
    const fRenamed = makeFile('REN-001', '/v/REN-001.mp4');
    const fRenamedHit = makeFile('REN-HIT-001', '/v/REN-HIT-001.mp4');
    const fAlready = makeFile('ALR-001', '/v/ALR-001.mp4');
    const fFresh = makeFile('FRS-001', '/v/FRS-001.mp4');
    const deferred = makeDeferred();
    const batchCalls = [];
    const bgCalls = [];
    const existingCard = makeCard('ALR-001', 'Already Searched');
    let resolved = false;

    const state = makeState([fRenamed, fRenamedHit, fAlready, fFresh], {
      _searchFileBackground: async (file, dmm) => {
        bgCalls.push({ path: file.path, number: file.number, dmm });
        file.searched = true;
      },
    });

    await withStubbedFetch(async () => {
      const run = state.searchAll();
      await waitFor(() => batchCalls.length > 0);
      assert.equal(batchCalls.length, 1, '批次端點必須被呼叫');
      assert.equal(resolved, false);
      assert.equal(bgCalls.length, 0);

      // 回應前改番號（舊回應 miss／hit 各一）+ 另一檔已被查
      fRenamed.number = 'REN-999';
      fRenamedHit.number = 'REN-HIT-999';
      fAlready.searched = true;
      fAlready.searchResults = [existingCard];

      resolved = true;
      deferred.resolve({
        ok: true,
        json: async () => ({
          results: {
            'REN-001': { status: 'miss' },
            'REN-HIT-001': { status: 'hit', data: makeCard('REN-HIT-001', 'Stale Hit') },
            'ALR-001': { status: 'hit', data: makeCard('ALR-001', 'Batch Override') },
            'FRS-001': { status: 'hit', data: makeCard('FRS-001', 'Fresh Hit') },
          },
        }),
      });
      await run;
    }, async (url, opts) => {
      batchCalls.push({ url, body: JSON.parse(opts.body) });
      return deferred.promise;
    });

    assert.equal(fAlready.searchResults[0].title, 'Already Searched', '已查檔不得被批次結果蓋掉');
    assert.equal(fFresh.searched, true);
    assert.equal(fFresh.searchResults[0].title, 'Fresh Hit');

    assert.equal(fRenamedHit.searchResults.length, 0, '改番號後不得拿到舊番號的批次命中卡');
    assert.notEqual(fRenamedHit.searchResults[0]?.number, 'REN-HIT-001');
    assert.notEqual(fRenamedHit.searchResults[0]?.title, 'Stale Hit');
    const renHitCall = bgCalls.find((c) => c.path === fRenamedHit.path);
    assert.ok(renHitCall, '改番號（舊回應 hit）檔仍須逐部查詢');
    assert.equal(renHitCall.number, 'REN-HIT-999');
    assert.equal(renHitCall.dmm, undefined, '改番號（舊回應 hit）者不得帶 dmm');

    const renCall = bgCalls.find((c) => c.path === fRenamed.path);
    assert.ok(renCall, '改番號檔仍須逐部查詢');
    assert.equal(renCall.number, 'REN-999');
    assert.equal(renCall.dmm, undefined, '排隊中改了番號不得帶舊的 dmm');
    assert.equal(state.batchState.processed, 4);
  }
});

test('dmm-batch: jump target and fields match per-file search', { timeout: 5000 }, async () => {
  // 子場景 A：批次命中第 3、5 檔（同番號兩檔驗證複本），第 1 檔沒中，第 2 檔逐部查命中 → 只跳一次、跳第 2 檔；欄位同形
  {
    const f0 = makeFile('JMP-001', '/v/JMP-001.mp4'); // 開始時目前顯示的檔（空白）
    const f1 = makeFile('JMP-002', '/v/JMP-002.mp4'); // miss → 逐部查命中
    const f2 = makeFile('DUP-003', '/v/DUP-003-a.mp4'); // 批次命中（同番號 A）
    const f3 = makeFile('JMP-004', '/v/JMP-004.mp4'); // miss
    const f4 = makeFile('DUP-003', '/v/DUP-003-b.mp4'); // 批次命中（同番號 B）
    const files = [f0, f1, f2, f3, f4];

    const batchCard = makeCard('DUP-003', 'Same Card');
    const perFileCard = makeCard('DUP-003', 'Same Card'); // 不同物件、相同內容

    const esUrls = [];
    const origES = globalThis.EventSource;
    const jumps = [];
    const batchCalls = [];

    globalThis.EventSource = class FakeEventSource {
      constructor(url) {
        this.url = url;
        esUrls.push(url);
        this.closed = false;
        setTimeout(() => {
          if (this.closed) return;
          const isHit = url.includes('JMP-002');
          this.onmessage?.({
            data: JSON.stringify({
              type: 'result',
              success: isHit,
              data: isHit ? [perFileCard] : [],
              has_more: false,
            }),
          });
        }, 0);
      }
      close() {
        this.closed = true;
      }
    };

    try {
      const state = makeState(files, {
        switchToFile(idx) {
          jumps.push(idx);
        },
      });

      await withStubbedFetch(async () => {
        await state.searchAll();
      }, async (url, opts) => {
        batchCalls.push({ url, body: JSON.parse(opts.body) });
        return {
          ok: true,
          json: async () => ({
            results: {
              'JMP-001': { status: 'miss' },
              'JMP-002': { status: 'miss' },
              'DUP-003': { status: 'hit', data: batchCard },
              'JMP-004': { status: 'miss' },
            },
          }),
        };
      });

      assert.equal(batchCalls.length, 1, '批次端點必須被呼叫');
      assert.deepEqual(batchCalls[0].body.numbers, ['JMP-001', 'JMP-002', 'DUP-003', 'JMP-004'], '段內重複番號只送一次');
      assert.equal(jumps.length, 1, '只跳一次');
      assert.equal(jumps[0], 1, '跳第一個有結果的檔（第 2 檔，索引 1）');

      // 批次命中檔與逐部命中檔欄位同形
      assert.equal(f2.searched, f1.searched);
      assert.equal(f2.hasMoreResults, f1.hasMoreResults);
      assert.deepEqual(f2.searchResults, f1.searchResults);
      assert.notStrictEqual(f2.searchResults[0], f4.searchResults[0], '同番號兩檔不得共用同一個物件');

      // 逐部請求帶 dmm=miss
      const jmp002Url = esUrls.find((u) => u.includes('JMP-002'));
      assert.ok(jmp002Url && jmp002Url.includes('dmm=miss'), `逐部請求須帶 dmm=miss，實得: ${jmp002Url}`);
      assert.equal(state.batchState.processed, 5);
    } finally {
      globalThis.EventSource = origES;
    }
  }

  // 子場景 B：第一個有結果的片在回應前被移除 → 跳下一個還在清單裡有結果的，processed == total
  {
    const f0 = makeFile('RM-001', '/v/RM-001.mp4'); // 開始時目前檔（空白）
    const f1 = makeFile('RM-002', '/v/RM-002.mp4'); // 第一個有結果，但回應前被移除
    const f2 = makeFile('RM-003', '/v/RM-003.mp4'); // 下一個還在清單裡有結果的
    const files = [f0, f1, f2];
    const deferred = makeDeferred();
    const batchCalls = [];
    const jumps = [];

    const state = makeState(files, {
      switchToFile(idx) {
        jumps.push({ idx, path: this.fileList[idx]?.path });
      },
      _searchFileBackground: async (file) => {
        file.searched = true;
        file.searchResults = [];
      },
    });

    await withStubbedFetch(async () => {
      const run = state.searchAll();
      await waitFor(() => batchCalls.length > 0);
      assert.equal(batchCalls.length, 1, '批次端點必須被呼叫');

      // 移除 f1（索引 1）；f2 前移到索引 1
      state.fileList.splice(1, 1);

      deferred.resolve({
        ok: true,
        json: async () => ({
          results: {
            'RM-001': { status: 'miss' },
            'RM-002': { status: 'hit', data: makeCard('RM-002') },
            'RM-003': { status: 'hit', data: makeCard('RM-003') },
          },
        }),
      });
      await run;
    }, async (url, opts) => {
      batchCalls.push({ url, body: JSON.parse(opts.body) });
      return deferred.promise;
    });

    assert.equal(jumps.length, 1, '只跳一次');
    assert.equal(jumps[0].idx, 1, '移除 f1 後 f2 的清單索引應為 1');
    assert.equal(jumps[0].path, f2.path, '應跳到仍在清單裡的 f2');
    assert.equal(state.batchState.processed, 3, '已移除的檔仍照計數，processed == total');
  }
});

test('dmm-batch: endpoint failure falls back to per-file search', { timeout: 5000 }, async () => {
  const modes = ['reject', 'non-2xx', 'bad-json'];
  for (const mode of modes) {
    const files = Array.from({ length: 60 }, (_, i) =>
      makeFile(`FB-${String(i + 1).padStart(3, '0')}`)
    );
    const batchCalls = [];
    const bgCalls = [];

    const state = makeState(files, {
      _searchFileBackground: async (file, dmm) => {
        bgCalls.push({ number: file.number, dmm });
        file.searched = true;
        file.searchResults = bgCalls.length % 2 === 0 ? [makeCard(file.number)] : [];
      },
    });

    await withStubbedFetch(async () => {
      await state.searchAll();
    }, async (url, opts) => {
      batchCalls.push({ url, body: JSON.parse(opts.body) });
      if (mode === 'reject') throw new Error('network down');
      if (mode === 'non-2xx') return { ok: false, status: 500, json: async () => ({}) };
      return { ok: true, json: async () => { throw new SyntaxError('bad json'); } };
    });

    assert.equal(batchCalls.length, 2, `${mode}: 60 檔預查須呼叫 2 次`);
    assert.equal(batchCalls[0].body.numbers.length, 50, `${mode}: 第 1 段 50 檔`);
    assert.equal(batchCalls[1].body.numbers.length, 10, `${mode}: 第 2 段 10 檔`);
    assert.equal(bgCalls.length, 60, `${mode}: 60 檔全逐部查`);
    assert.ok(bgCalls.every((c) => c.dmm === undefined), `${mode}: 不得帶 dmm`);
    assert.equal(state.batchState.success + state.batchState.failed, 60, `${mode}: 成功＋失敗＝60`);
    assert.equal(state.batchState.processed, 60, `${mode}: processed == 60`);
  }
});

test('dmm-batch: pause holds new requests until resume', { timeout: 5000 }, async () => {
  const f0 = makeFile('PZ-001'); // 批次命中
  const f1 = makeFile('PZ-002'); // miss → 暫停中不得發逐部查詢
  const f2 = makeFile('PZ-003'); // miss → 暫停中不得發逐部查詢
  const deferred = makeDeferred();
  const batchCalls = [];
  const bgCalls = [];
  let resolved = false;

  const state = makeState([f0, f1, f2], {
    _searchFileBackground: async (file, dmm) => {
      bgCalls.push({ number: file.number, dmm });
      file.searched = true;
      file.searchResults = [makeCard(file.number)];
    },
  });

  try {
    await withStubbedFetch(async () => {
      const run = state.searchAll();
      await waitFor(() => batchCalls.length > 0);
      assert.equal(batchCalls.length, 1, '批次端點必須被呼叫');
      assert.equal(resolved, false, '回應尚未 resolve');
      assert.equal(bgCalls.length, 0, '回應前查詢請求應為 0');

      // 回應前按暫停
      await state.searchAll();
      assert.equal(state.batchState.isPaused, true);

      // 回應到達 → 命中照寫照算，但不發新逐部查詢
      resolved = true;
      deferred.resolve({
        ok: true,
        json: async () => ({
          results: {
            'PZ-001': { status: 'hit', data: makeCard('PZ-001') },
            'PZ-002': { status: 'miss' },
            'PZ-003': { status: 'miss' },
          },
        }),
      });

      await waitFor(() => f0.searched === true);
      assert.equal(f0.searched, true, '暫停中到達的命中照樣寫入');
      assert.equal(state.batchState.success, 1, '暫停中到達的命中照樣計數');
      assert.equal(state.batchState.processed, 1);

      // 多等幾個 tick 確認沒有偷發逐部請求
      await new Promise((r) => setTimeout(r, 20));
      assert.equal(bgCalls.length, 0, '暫停期間逐部查詢請求應為 0');

      // 再按一次繼續 → 剩下的查完
      await state.searchAll();
      assert.equal(state.batchState.isPaused, false);
      await run;
    }, async (url, opts) => {
      batchCalls.push({ url, body: JSON.parse(opts.body) });
      return deferred.promise;
    });

    assert.equal(bgCalls.length, 2, '繼續後剩下 2 檔應查完');
    assert.equal(state.batchState.processed, 3, 'processed == total');
    assert.equal(state.batchState.success, 3);
  } finally {
    if (state._batchCheckInterval) {
      clearInterval(state._batchCheckInterval);
      state._batchCheckInterval = null;
    }
    state.batchState.runId++;
  }
});
