/**
 * recent-search.js 純函式測試（TASK-221b-T1）
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readList, pushWord, typingStep } from '../recent-search.js';

function memStorage(initial = {}) {
    const store = { ...initial };
    return {
        store,
        getItem(k) {
            return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null;
        },
        setItem(k, v) {
            store[k] = String(v);
        },
        removeItem(k) {
            delete store[k];
        },
    };
}

test('[221b-T1-2] 存取：上限 5、去重（大小寫／全半形）、清除', () => {
    // 上限 5、第 6 筆擠掉最舊
    let list = [];
    for (const w of ['a', 'b', 'c', 'd', 'e']) {
        list = pushWord(list, w);
    }
    assert.deepEqual(list, ['e', 'd', 'c', 'b', 'a']);
    list = pushWord(list, 'f');
    assert.deepEqual(list, ['f', 'e', 'd', 'c', 'b']);
    assert.equal(list.length, 5);

    // 大小寫去重：最新拼法在最上、只一筆
    list = pushWord(['abc', 'x'], 'ABC');
    assert.deepEqual(list, ['ABC', 'x']);

    // 全半形去重（NFKC）：Ａ → a
    list = pushWord(['a', 'z'], 'Ａ');
    assert.deepEqual(list, ['Ａ', 'z']);
    list = pushWord(['Ａ'], 'a');
    assert.deepEqual(list, ['a']);

    // >100 字不記
    const long = 'x'.repeat(101);
    list = pushWord(['keep'], long);
    assert.deepEqual(list, ['keep']);

    // 空白／純空白不記
    list = pushWord(['keep'], '   ');
    assert.deepEqual(list, ['keep']);
    list = pushWord(['keep'], '');
    assert.deepEqual(list, ['keep']);

    // readList：合法
    const s = memStorage({ openaver_recent_searches: JSON.stringify(['one', 'two']) });
    assert.deepEqual(readList(s), ['one', 'two']);

    // readList：>5 截斷
    const s5 = memStorage({
        openaver_recent_searches: JSON.stringify(['1', '2', '3', '4', '5', '6']),
    });
    assert.deepEqual(readList(s5), ['1', '2', '3', '4', '5']);

    // readList：trim 後空／>100 過濾
    const sBad = memStorage({
        openaver_recent_searches: JSON.stringify(['  ok  ', '   ', 'y'.repeat(101), 'fine']),
    });
    assert.deepEqual(readList(sBad), ['ok', 'fine']);

    // readList：例外／非字串陣列 → 空
    assert.deepEqual(readList(memStorage({ openaver_recent_searches: '{bad' })), []);
    assert.deepEqual(readList(memStorage({ openaver_recent_searches: JSON.stringify([1, 'a']) })), []);
    assert.deepEqual(readList(memStorage({ openaver_recent_searches: JSON.stringify({ a: 1 }) })), []);
    const throwGet = {
        getItem() {
            throw new Error('denied');
        },
        setItem() {},
    };
    assert.deepEqual(readList(throwGet), []);

    // 清除後 readList 為空（寫入空陣列）
    const cleared = memStorage({ openaver_recent_searches: JSON.stringify(['x']) });
    cleared.setItem('openaver_recent_searches', JSON.stringify([]));
    assert.deepEqual(readList(cleared), []);
});
