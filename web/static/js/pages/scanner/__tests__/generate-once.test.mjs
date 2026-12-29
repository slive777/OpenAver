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

function makeState() {
  const s = stateScan();
  s.showToast = () => {};
  s.clearLogs = () => {};
  s.flushLogs = () => {};
  s.loadStats = async () => {};
  s.checkMissing = async () => {};
  return s;
}

test('double click on update starts one run', async () => {
  const origEventSource = globalThis.EventSource;
  const origDispatch = window.dispatchEvent;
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
    const s = makeState();
    s.configReadState = 'ok';
    s.directories = [{ path: '/a', readonly: false, output_path: '' }];
    s.folderSnapshot = JSON.stringify([]);

    let saveCalls = 0;
    const resolvers = [];
    s.saveConfig = () => {
      saveCalls += 1;
      return new Promise((resolve) => {
        resolvers.push(resolve);
      });
    };

    const p1 = s.generate();
    const p2 = s.generate();

    // Release every pending saveConfig promise so mutations never hang
    for (const resolve of resolvers) {
      resolve(true);
    }
    await Promise.all([p1, p2]);

    assert.equal(saveCalls, 1);
    assert.equal(esInstances.length, 1);

    esInstances[0].onmessage({
      data: JSON.stringify({ type: 'done', video_count: 1, output_path: '/o' }),
    });
    assert.equal(esInstances.filter((es) => !es.closed).length, 0);

    // saveConfig returns false -> does not open EventSource; retry opens one
    s.directories = [{ path: '/b', readonly: false, output_path: '' }];
    s.saveConfig = async () => false;
    await s.generate();
    assert.equal(esInstances.length, 1);

    s.saveConfig = async () => true;
    await s.generate();
    assert.equal(esInstances.length, 2);

    esInstances[1].onmessage({
      data: JSON.stringify({ type: 'done', video_count: 1, output_path: '/o' }),
    });
    assert.equal(esInstances.filter((es) => !es.closed).length, 0);
  } finally {
    globalThis.EventSource = origEventSource;
    window.dispatchEvent = origDispatch;
    if (origLocalStorageDesc) {
      Object.defineProperty(globalThis, 'localStorage', origLocalStorageDesc);
    } else {
      delete globalThis.localStorage;
    }
  }
});
