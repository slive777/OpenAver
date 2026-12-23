// 227d：離頁記位置、回來放回。純函式，不碰 window／Alpine；片庫與搜尋頁共用。
export const SHOWCASE_PLACE_KEY = 'openaver:place:showcase';

export function readPlace(key) {
    try {
        const rec = JSON.parse(sessionStorage.getItem(key));
        return rec && typeof rec === 'object' ? rec : null;
    } catch (_e) { return null; }
}

export function writePlace(key, rec) {
    try { sessionStorage.setItem(key, JSON.stringify(rec)); } catch (_e) { /* storage 不可用 */ }
}

export function clearPlace(key) {
    try { sessionStorage.removeItem(key); } catch (_e) { /* storage 不可用 */ }
}

export function navigationType() {
    try { return performance.getEntriesByType('navigation')[0]?.type || ''; } catch (_e) { return ''; }
}

// 人已經在這一頁又點側欄同一頁
export function isSamePageNavigate(navType, referrer, href) {
    if (navType !== 'navigate' || !referrer) return false;
    try {
        const from = new URL(referrer);
        const to = new URL(href);
        return from.origin === to.origin && from.pathname === to.pathname;
    } catch (_e) { return false; }
}

// 第一張「中心在視窗頂以下」的卡；全都捲過去了回最後一張；沒有卡回 -1
export function anchorIndex(rects) {
    const i = rects.findIndex((r) => r.top + r.height / 2 > 0);
    return i >= 0 ? i : rects.length - 1;
}

// now = { wall, search, random, navType, referrer, href }
export function usableShowcasePlace(rec, now) {
    if (!rec) return false;
    if (isSamePageNavigate(now.navType, now.referrer, now.href)) return false;
    if (now.random && now.navType === 'reload') return false;
    if (rec.wall !== now.wall) return false;
    if (now.search && now.search !== rec.search) return false;
    return true;
}

// snap = { armed, actressWall, search, page, paths, rects, seed, names }；paths＝本頁的影片 path 或女優名
export function saveShowcasePlace(snap) {
    if (!snap.armed) return;
    const rects = snap.rects;
    if (!rects.length) { clearPlace(SHOWCASE_PLACE_KEY); return; }
    const atTop = rects[0].top >= 0;
    const i = atTop ? -1 : anchorIndex(rects);
    writePlace(SHOWCASE_PLACE_KEY, {
        wall: snap.actressWall ? 'actress' : 'video',
        search: snap.search,
        page: snap.page,
        atTop: atTop,
        anchor: atTop ? null : snap.paths[i],
        top: atTop ? 0 : rects[i].top,
        seed: snap.seed ?? null,
        names: snap.names ?? null,
    });
}

// 227d：隨機排序的穩定亂數（同 seed 同 key 同值）
export function seededRank(seed, key) {
    let h = (0x811c9dc5 ^ seed) >>> 0;
    const s = String(key || '');
    for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193) >>> 0;
    h = Math.imul(h ^ (h >>> 16), 0x85ebca6b) >>> 0;
    h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35) >>> 0;
    return (h ^ (h >>> 16)) >>> 0;
}

// 227d-T2：搜尋結果格牆。rec = { query, index, top }；query 空字串＝分不出是哪一批結果
export const SEARCH_PLACE_KEY = 'openaver:place:search';

// now = { query, navType, referrer, href }
export function usableSearchPlace(rec, now) {
    if (!rec || !now.query) return false;
    if (isSamePageNavigate(now.navType, now.referrer, now.href)) return false;
    return rec.query === now.query;
}

// snap = { armed, query, rects }；不在結果格牆時呼叫端給 query: ''
export function saveSearchPlace(snap) {
    if (!snap.armed) return;
    const rects = snap.rects;
    if (!snap.query || !rects.length) { clearPlace(SEARCH_PLACE_KEY); return; }
    const i = anchorIndex(rects);
    writePlace(SEARCH_PLACE_KEY, { query: snap.query, index: i, top: rects[i].top });
}
