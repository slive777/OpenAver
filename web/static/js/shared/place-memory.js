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
    if (now.random) return false;
    if (rec.wall !== now.wall) return false;
    if (now.search && now.search !== rec.search) return false;
    return true;
}

// snap = { armed, actressWall, random, search, page, paths, rects }
export function saveShowcasePlace(snap) {
    if (snap.actressWall || snap.random) { clearPlace(SHOWCASE_PLACE_KEY); return; }
    if (!snap.armed) return;
    const rects = snap.rects;
    if (!rects.length) { clearPlace(SHOWCASE_PLACE_KEY); return; }
    const atTop = rects[0].top >= 0;
    const i = atTop ? -1 : anchorIndex(rects);
    writePlace(SHOWCASE_PLACE_KEY, {
        wall: 'video',
        search: snap.search,
        page: snap.page,
        atTop: atTop,
        anchor: atTop ? null : snap.paths[i],
        top: atTop ? 0 : rects[i].top,
    });
}
