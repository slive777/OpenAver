import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
window.t = (k) => k;

register(
  new URL('../../search/__tests__/alias-loader.mjs', import.meta.url),
  import.meta.url,
);

const { stateScan } = await import('../state-scan.js');

function makeConfigData(directories = []) {
  return {
    success: true,
    data: {
      gallery: {
        directories: structuredClone(directories),
      },
      scraper: {},
    },
    resolved: { gallery_output_path: '/resolved' },
    cf_window_proxy_restart_needed: false,
  };
}

function makeState({ onBrowseDir } = {}) {
  const s = stateScan();
  s.showToast = () => {};
  s.openBrowseDir = (...args) => {
    if (onBrowseDir) onBrowseDir(...args);
  };
  s.clearLogs = () => {};
  s.flushLogs = () => {};
  s.loadStats = async () => {};
  s.checkMissing = async () => {};
  return s;
}

function makeFakeLocalStorage() {
  const store = new Map();
  return {
    getItem(key) {
      return store.has(key) ? store.get(key) : null;
    },
    setItem(key, value) {
      store.set(key, String(value));
    },
    removeItem(key) {
      store.delete(key);
    },
    clear() {
      store.clear();
    },
  };
}

test('unread folder list is never written', async () => {
  const origFetch = globalThis.fetch;
  const origDispatch = window.dispatchEvent;
  const origPywebview = window.pywebview;
  delete window.pywebview;
  window.dispatchEvent = () => true;

  try {
    // (a) GET 丟例外，之後網路恢復
    let putA = 0;
    let browseA = 0;
    let failGetA = true;
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === 'PUT') {
        putA += 1;
        return { json: async () => ({ success: true }) };
      }
      if (failGetA) {
        throw new Error('network down');
      }
      return { json: async () => makeConfigData([{ path: '/existing' }]) };
    };
    const sA = makeState({ onBrowseDir: () => { browseA += 1; } });
    await sA.loadConfig();
    failGetA = false;
    sA.addFolderPath('/drop-desktop');
    sA.manualPath = '/manual-path';
    sA.addManualPath();
    sA.handleDrop({ preventDefault() {} });
    await sA.saveConfig();

    const cellA = {
      putCount: putA,
      dirCount: sA.directories.length,
      browseCount: browseA,
      configUnreadable: sA.configUnreadable,
    };

    // (b) GET 回 success:false，之後網路恢復
    let putB = 0;
    let failGetB = true;
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === 'PUT') {
        putB += 1;
        return { json: async () => ({ success: true }) };
      }
      if (failGetB) {
        return { json: async () => ({ success: false, error: 'boom' }) };
      }
      return { json: async () => makeConfigData([{ path: '/existing' }]) };
    };
    const sB = makeState();
    await sB.loadConfig();
    failGetB = false;
    await sB.saveConfig();

    const cellB = {
      putCount: putB,
      configUnreadable: sB.configUnreadable,
    };

    // (c) 第一個 GET 還沒回，後續 GET 立刻回 success
    let putC = 0;
    let getCountC = 0;
    let releaseFirstGet;
    const firstGetPromise = new Promise((resolve) => {
      releaseFirstGet = resolve;
    });
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === 'PUT') {
        putC += 1;
        return { json: async () => ({ success: true }) };
      }
      getCountC += 1;
      if (getCountC === 1) {
        await firstGetPromise;
      }
      return { json: async () => makeConfigData([{ path: '/existing' }]) };
    };
    const sC = makeState();
    const loadPromiseC = sC.loadConfig();
    sC.addFolderPath('/while-reading');
    await sC.saveConfig();

    const cellC = {
      putCount: putC,
      dirCount: sC.directories.length,
    };

    releaseFirstGet();
    await loadPromiseC;

    assert.deepEqual(cellA, {
      putCount: 0,
      dirCount: 0,
      browseCount: 0,
      configUnreadable: true,
    }, 'cell (a): GET throws then network recovers');
    assert.deepEqual(cellB, {
      putCount: 0,
      configUnreadable: true,
    }, 'cell (b): GET success:false then network recovers');
    assert.deepEqual(cellC, {
      putCount: 0,
      dirCount: 0,
    }, 'cell (c): GET still pending');
  } finally {
    globalThis.fetch = origFetch;
    window.dispatchEvent = origDispatch;
    if (origPywebview === undefined) {
      delete window.pywebview;
    } else {
      window.pywebview = origPywebview;
    }
  }
});

test('empty library can still add first folder', async () => {
  const origFetch = globalThis.fetch;
  const origDispatch = window.dispatchEvent;
  window.dispatchEvent = () => true;

  const puts = [];
  globalThis.fetch = async (url, opts) => {
    if (opts?.method === 'PUT') {
      puts.push(JSON.parse(opts.body));
      return { json: async () => ({ success: true }) };
    }
    return { json: async () => makeConfigData([]) };
  };

  try {
    const s = makeState();
    await s.loadConfig();
    s.addFolderPath('/first-folder');
    s.manualPath = '/second-folder';
    s.addManualPath();
    const saved = await s.saveConfig();

    assert.equal(saved, true);
    assert.equal(puts.length, 1);
    assert.deepEqual(
      puts[0].gallery.directories.map((d) => d.path),
      ['/first-folder', '/second-folder'],
    );
  } finally {
    globalThis.fetch = origFetch;
    window.dispatchEvent = origDispatch;
  }
});

test('folder added during update stays unsaved', async () => {
  const origFetch = globalThis.fetch;
  const origDispatch = window.dispatchEvent;
  const origEventSource = globalThis.EventSource;
  const origLocalStorageDesc = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');

  window.dispatchEvent = () => true;
  Object.defineProperty(globalThis, 'localStorage', {
    value: makeFakeLocalStorage(),
    configurable: true,
    writable: true,
  });

  const esInstances = [];
  globalThis.EventSource = class FakeEventSource {
    constructor(url) {
      this.url = url;
      this.closed = false;
      this.onmessage = null;
      this.onerror = null;
      esInstances.push(this);
    }
    close() {
      this.closed = true;
    }
  };

  try {
    // (a) generate() 後加資料夾，送 done → 離開判定要跳確認視窗，再 saveConfig PUT 含新資料夾
    const putsA = [];
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === 'PUT') {
        putsA.push(JSON.parse(opts.body));
        return { json: async () => ({ success: true }) };
      }
      return { json: async () => makeConfigData([{ path: '/initial' }]) };
    };
    const sA = makeState();
    await sA.loadConfig();
    await sA.generate();
    sA.addFolderPath('/added-during-generate');
    esInstances.at(-1).onmessage({
      data: JSON.stringify({ type: 'done', video_count: 1, output_path: '/o' }),
    });
    const guardA = sA.shouldWarnBeforeLeave();
    const savedA = await sA.saveConfig();

    const cellA = {
      shouldWarn: guardA.shouldWarn,
      useModal: guardA.useModal,
      saved: savedA,
      putPaths: putsA.at(-1)?.gallery.directories.map((d) => d.path) ?? [],
    };

    // (b) PUT 回應前加資料夾 → 成功後 isFolderDirty true，且那次 PUT 不含它
    const putsB = [];
    let sB;
    globalThis.fetch = async (url, opts) => {
      if (opts?.method === 'PUT') {
        putsB.push(JSON.parse(opts.body));
        sB.addFolderPath('/added-during-put');
        return { json: async () => ({ success: true }) };
      }
      return { json: async () => makeConfigData([{ path: '/initial' }]) };
    };
    sB = makeState();
    await sB.loadConfig();
    sB.addFolderPath('/before-put');
    const savedB = await sB.saveConfig();

    const cellB = {
      saved: savedB,
      isFolderDirty: sB.isFolderDirty,
      putPaths: putsB[0]?.gallery.directories.map((d) => d.path) ?? [],
    };

    assert.deepEqual(cellA, {
      shouldWarn: true,
      useModal: true,
      saved: true,
      putPaths: ['/initial', '/added-during-generate'],
    }, 'cell (a): folder added during generate stays unsaved');
    assert.deepEqual(cellB, {
      saved: true,
      isFolderDirty: true,
      putPaths: ['/initial', '/before-put'],
    }, 'cell (b): folder added during PUT stays unsaved');
  } finally {
    globalThis.fetch = origFetch;
    window.dispatchEvent = origDispatch;
    globalThis.EventSource = origEventSource;
    if (origLocalStorageDesc) {
      Object.defineProperty(globalThis, 'localStorage', origLocalStorageDesc);
    } else {
      delete globalThis.localStorage;
    }
  }
});
