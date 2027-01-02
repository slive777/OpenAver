// 瀏覽頁：整頁真的狀態＋假伺服器。伺服器記著片庫，重開頁面看到的就是使用者之後會看到的。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openPage } from '../../../shared/__tests__/page-harness.mjs';
import { press } from '../../../shared/__tests__/page-buttons.mjs';

const GB = 1024 ** 3;
const video = (number, more = {}) => ({ path: `/v/${number}.mp4`, number, title: number, actresses: '', maker: '', release_date: '2024-01-01', size: GB, mtime: 1, user_rating: 0, user_tags: [], sample_images: [], cover_url: '/c.jpg', has_cover: true, ...more });
const names = (s) => s.paginatedVideos.map((v) => v.number);
const settle = () => new Promise((r) => setTimeout(r));

// 假伺服器：精選、移除都真的改 videos
function library(videos, { actresses = [] } = {}) {
    return (method, url, body) => {
        const [path, query] = url.split('?');
        if (path === '/api/showcase/videos') return { success: true, videos };
        if (path === '/api/actresses') return { success: true, actresses };
        if (path.startsWith('/api/actresses/') && method === 'DELETE') return { success: true };
        if (path === '/api/user-rating') {
            const tier = { none: 0, bronze: 1, silver: 2, gold: 3 }[body.tier];
            const paths = body.paths || [body.file_path];
            paths.forEach((p) => { videos.find((v) => v.path === p).user_rating = tier; });
            return { success: true, results: paths.map(() => ({ ok: true })), affected_paths: paths };
        }
        if (path === '/api/showcase/video' && method === 'DELETE') {
            const gone = new URLSearchParams(query).get('path');
            videos.splice(videos.findIndex((v) => v.path === gone), 1);
            return { success: true };
        }
    };
}
async function openWall(videos, opts) {
    const page = await openPage('showcase', library(videos, opts));
    await page.state.init();
    return page;
}

// 依序按排序選單的每一項；order 是「由大到小」該有的樣子
async function eachSort(page, prefix, orders, shown, reverse) {
    for (const [key, want] of Object.entries(orders)) {
        page.state.sortOpen = page.state.actressSortOpen = true;
        await press(page, 'showcase', `${prefix}.${key}`);
        assert.deepEqual(shown(), want, `按「${key}」`);
        reverse();
        assert.deepEqual(shown(), [...want].reverse(), `按「${key}」再反向`);
        reverse();
    }
}

test('影片排序選單：按哪一項就照哪一項排', async () => {
    localStorage.clear();
    const page = await openWall([
        video('B-2', { title: '3', actresses: '2', maker: 'M1', release_date: '2023-05-01', size: 900 * 1024 ** 2, mtime: 30 }),
        video('C-1', { title: '1', actresses: '3', maker: 'M3', release_date: '2025-01-01', size: 4 * GB, mtime: 10 }),
        video('A-3', { title: '2', actresses: '1', maker: 'M2', release_date: '2024-02-02', size: 12 * GB, mtime: 20 }),
    ]);
    await eachSort(page, 'showcase.sort', {
        num: ['C-1', 'B-2', 'A-3'], title: ['B-2', 'A-3', 'C-1'], actor: ['C-1', 'B-2', 'A-3'], maker: ['C-1', 'A-3', 'B-2'],
        size: ['A-3', 'C-1', 'B-2'], mdate: ['B-2', 'A-3', 'C-1'], date: ['C-1', 'A-3', 'B-2'],
    }, () => names(page.state), () => page.state.toggleOrder());
});

test('同值、空值、多版本的片不會排錯位置', async () => {
    localStorage.clear();
    const multiDef = video('MV-1', { release_date: '2024-05-01', title: 'Def', mtime: 10, size: 2 * GB });
    const multiNew = video('MV-1', { path: '/v/MV-1-alt.mp4', release_date: '2026-01-01', title: 'New', mtime: 500, size: 9 * GB });
    const page = await openWall([
        video('TIE-1', { release_date: '2024-05-01', title: 'Same', mtime: 100, size: 5 * GB }),
        { ...multiDef, versions: [multiDef, multiNew] },
        video('EMPTY-S', { release_date: '', title: '', mtime: 0, size: 0 }),
        video('EMPTY-N', { release_date: null, title: null, mtime: null, size: null }),
        video('MISS-F', { release_date: undefined, title: undefined, mtime: undefined, size: undefined }),
        video('MID-1', { release_date: '2025-01-01', title: 'Mid', mtime: 200, size: 3 * GB }),
    ]);

    // 依加入時間排：多版本看最新 mtime (500 > 200 > 100)，不看預設版本 mtime (10)
    page.state.sortOpen = true;
    await press(page, 'showcase', 'showcase.sort.mdate');
    assert.deepEqual(names(page.state), ['MV-1', 'MID-1', 'TIE-1', 'EMPTY-S', 'EMPTY-N', 'MISS-F'], 'mdate desc');
    page.state.toggleOrder();
    assert.deepEqual(names(page.state), ['EMPTY-S', 'EMPTY-N', 'MISS-F', 'TIE-1', 'MID-1', 'MV-1'], 'mdate asc（空值同值維持原先後）');
    page.state.toggleOrder();

    // 依日期排：多版本看預設版本日期 (2024-05-01)；同值 (TIE-1, MV-1) 正反向皆維持原先後；空值排最小端
    page.state.sortOpen = true;
    await press(page, 'showcase', 'showcase.sort.date');
    assert.deepEqual(names(page.state), ['MID-1', 'TIE-1', 'MV-1', 'EMPTY-S', 'EMPTY-N', 'MISS-F'], 'date desc');
    page.state.toggleOrder();
    assert.deepEqual(names(page.state), ['EMPTY-S', 'EMPTY-N', 'MISS-F', 'TIE-1', 'MV-1', 'MID-1'], 'date asc（同值與空值維持原先後）');
    page.state.toggleOrder();

    // 依大小排：多版本看預設版本 size (2GB)；空值當 0 排最小端
    page.state.sortOpen = true;
    await press(page, 'showcase', 'showcase.sort.size');
    assert.deepEqual(names(page.state), ['TIE-1', 'MID-1', 'MV-1', 'EMPTY-S', 'EMPTY-N', 'MISS-F'], 'size desc');
    page.state.toggleOrder();
    assert.deepEqual(names(page.state), ['EMPTY-S', 'EMPTY-N', 'MISS-F', 'MV-1', 'MID-1', 'TIE-1'], 'size asc');
});

test('女優牆：排序選單照按的排；移除一位，消失的就是那一位', async () => {
    localStorage.clear();
    const actresses = [
        { name: '一花', recent_score: 1, created_at: '2024-01-01', age: 35, height: '170cm', cup: 'D' },
        { name: '二葉', recent_score: 5, created_at: '2024-03-01', age: 25, height: '150cm', cup: 'H' },
        { name: '三葉', recent_score: 3, created_at: '2024-05-01', age: 30, height: '175cm', cup: 'B' },
    ];
    const page = await openWall([video('A-1', { actresses: '一花' }), video('A-2', { actresses: '一花,二葉' })], { actresses });
    const s = page.state;
    s.toggleActressMode();
    await settle();
    const wall = () => s.paginatedActresses.map((a) => a.name);
    await eachSort(page, 'showcase.sort.actress', {
        video_count: ['一花', '二葉', '三葉'], name: ['二葉', '三葉', '一花'], age: ['一花', '三葉', '二葉'],
        height: ['三葉', '一花', '二葉'], cup: ['二葉', '一花', '三葉'], added_at: ['三葉', '二葉', '一花'], recent: ['二葉', '三葉', '一花'],
    }, wall, () => s.toggleActressOrder());

    s.openActressLightbox(1);
    assert.equal(s.currentLightboxActress.name, '三葉');
    s.openRemoveActressModal();
    await s.confirmRemoveActress();
    assert.deepEqual(page.calls.filter((c) => c.method === 'DELETE').map((c) => decodeURIComponent(c.path)), ['/api/actresses/三葉']);
    assert.deepEqual(wall(), ['二葉', '一花'], '移除三葉，消失的卻是別人');
});

test('燈箱的星、右鍵選單的星、移除：動到的都是眼前那一部，重開還在', async () => {
    localStorage.clear();
    const videos = [video('A-1', { release_date: '2021-01-01' }), video('B-2', { release_date: '2022-01-01' }), video('C-3', { release_date: '2023-01-01' })];
    const page = await openWall(videos);
    const s = page.state;
    const starred = (x) => x.paginatedVideos.map((v) => [v.number, v.user_rating]);
    assert.deepEqual(names(s), ['C-3', 'B-2', 'A-1']);

    s.openLightbox(0);
    await press(page, 'showcase', 'showcase.pick.add_aria');
    assert.deepEqual(starred(s), [['C-3', 3], ['B-2', 0], ['A-1', 0]], '燈箱的星');
    s.closeLightbox();
    const card = { getAttribute: () => '/v/A-1.mp4', closest: (sel) => (sel === '[data-wall-path]' ? card : null) };
    s.wallMenuContextMenu({ target: card, button: 2, clientX: 9, clientY: 9, preventDefault() {} });
    await press(page, 'showcase', 'showcase.pick.add_aria', { item: s.wallMenu.items.find((i) => i.id === 'pick') });
    await settle();
    assert.deepEqual(starred(s), [['C-3', 3], ['B-2', 0], ['A-1', 3]], '右鍵選單的星');

    s.openLightbox(0);
    s.openDeleteVideoModal();
    await press(page, 'showcase', 'showcase.video.delete_modal.confirm');
    await settle();
    assert.deepEqual(names(s), ['B-2', 'A-1'], '移除的是 C-3，消失的卻是別部');
    assert.equal(s.lightboxOpen, false);
    assert.deepEqual(starred((await openWall(videos)).state), [['B-2', 0], ['A-1', 3]]);
});

test('離開再回來：同一個條件、停在剛才那一部，就算它換到別頁', async () => {
    localStorage.clear();
    globalThis.__SHOWCASE_CONFIG__ = { items_per_page: 2 };
    try {
        const videos = ['A-1', 'A-2', 'A-3', 'A-4', 'B-9'].map((n, i) => video(n, { release_date: `2024-01-0${9 - i}` }));
        const page = await openWall(videos);
        page.state.search = 'A-';
        page.state.onSearchChange();
        page.state.nextPage();
        assert.deepEqual(names(page.state), ['A-3', 'A-4']);
        document.querySelectorAll = () => [-50, 300].map((top) => ({ getBoundingClientRect: () => ({ top, height: 200 }) }));   // 第一張捲過一點
        page.listeners.filter(([type]) => type === 'pagehide').forEach(([, fn]) => fn());

        videos.splice(0, 2);   // 前面兩部被移走，A-3 現在在第 1 頁
        videos.push(...['A-5', 'A-6', 'A-7'].map((n) => video(n, { release_date: '2023-01-01' })));
        const { state } = await openWall(videos);
        assert.equal(state.search, 'A-');
        assert.deepEqual(names(state), ['A-3', 'A-4'], '沒停在剛才看的那一部');
    } finally {
        delete globalThis.__SHOWCASE_CONFIG__;
        document.querySelectorAll = () => [];
        sessionStorage.clear();
    }
});

test('封面檔壞了換成佔位圖；燈箱浮窗靠近螢幕底時往上移，不會被切掉', async () => {
    const page = await openWall([video('A-1')]);
    const s = page.state;
    const [v] = s.paginatedVideos;
    const img = { src: '/c.jpg' };
    s.handleCoverError(v, { target: img });
    assert.match(img.src, /^data:image\/svg/, '留著破圖');
    assert.equal(v.has_cover, false);

    s.openLightbox(0);
    const box = (top, bottom) => ({ getBoundingClientRect: () => ({ left: 100, right: 400, top, bottom }) });
    s.$refs.lbxPopHost = { querySelector: () => ({ ...box(0, 120), offsetWidth: 300, offsetHeight: 120 }) };
    s.lbxPopOpen('otitle', { ...box(720, 750), closest: () => ({ querySelector: () => box(0, 500) }) }, { mode: 'hover' });
    assert.equal(s.lbxPop.placed, true);
    assert.ok(parseFloat(s.lbxPop.style.top) + 120 <= innerHeight, `浮窗底 ${parseFloat(s.lbxPop.style.top) + 120}，螢幕高 ${innerHeight}`);
});
