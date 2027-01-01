// 整批搜尋、單片整理：每個檔拿到自己的資料；按哪一列就整理哪一列，用的是那一列自己選的那筆結果。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';

const file = (number, more = {}) => ({ path: `/下載/${number}.mp4`, filename: `${number}.mp4`, number, searched: false, searchResults: [], selectedCandidateIndex: 0, has_nfo: false, skipReason: '', user_tags: [], ...more });
const card = (number, title = number) => ({ number, title, actors: [], tags: [], cover: '' });

test('整批搜尋後整理別列：資料不會配錯檔，也不會套用正在看的那一列選的結果', async () => {
    const page = await openPage('search', (method, path, body) => {
        // 伺服器回的順序跟清單不同
        if (path === '/api/search/dmm-batch') return { success: true, results: Object.fromEntries([...body.numbers].reverse().map((n) => [n, { status: 'hit', data: card(n) }])) };
        if (path === '/api/scrape-single') return { success: true };
    });
    await import('../file.js');
    const s = page.state;
    s.listMode = 'file';
    s.fileList = ['A-1', 'B-2', 'C-3'].map((n) => file(n));
    await s.searchAll();
    assert.deepEqual(s.fileList.map((f) => f.searchResults[0]?.number), ['A-1', 'B-2', 'C-3'], '搜尋結果配到別的檔');

    s.fileList[0].searchResults.push(card('A-1', '第二筆'));
    s.fileList[1].searchResults.push(card('B-2', '不要這筆'));
    s.currentFileIndex = 0;   // 正在看第一列，選了第二筆
    s.searchResults = s.fileList[0].searchResults;
    s.currentIndex = 1;
    await s.scrapeSingle(1);
    await s.scrapeSingle(0);
    assert.deepEqual(page.sent('POST', '/api/scrape-single').map(({ body }) => [body.file_path, body.number, body.metadata.title]), [
        ['/下載/B-2.mp4', 'B-2', 'B-2'],
        ['/下載/A-1.mp4', 'A-1', '第二筆'],
    ], '按的那一列、用它自己選的那筆');
});
