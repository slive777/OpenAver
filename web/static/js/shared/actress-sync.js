/**
 * actress-sync.js — syncActressFields：純函式、女優 photo/focal 四欄 by-name 部分寫入邏輯
 * （100b-T4，抽取自 state-lightbox.js 的 `_syncActressesArray`）。
 *
 * 抽出理由（可測試性）：`state-lightbox.js` 頂層 `import ... from '@/showcase/state-base.js'`
 * 用的是 browser-only importmap alias（`base.html:696` 的 `<script type="importmap">`），
 * plain Node 的 ESM resolver 不認得，故該檔任何 export 都無法被 node:test 直接 import——
 * 同一限制已記在 `mask-geometry.js` 開頭（100b-T2a 先例）。本檔只用無 alias 的相對 import
 * （其實本函式零依賴），`state-lightbox.js` 的 `_syncActressesArray(name, data)` 保留既有
 * 呼叫契約（三個呼叫點 `this._syncActressesArray(capturedName, data)` 不變），內部委派本函式。
 *
 * 四欄擴充（100b-T4，plan-100b CD-10）：原本只寫 `photo_url`/`photo_source` 兩欄，未帶
 * `auto_focal`/`crop_mode`。`confirmMask()` 只送 `{auto_focal, crop_mode}`（不含 photo_url）
 * ⇒ 逐欄 `'key' in data` 判斷、不整包 `Object.assign(target, data)`——避免「沒傳的欄位」被
 * 覆蓋成 `undefined`（同 gotchas-frontend G5「`??`/`||` 吞合法值」的精神變體：這裡不是 falsy
 * 陷阱，而是「沒傳」≠「傳了空值」，不可用無條件整包覆蓋）。
 *
 * 209a-T3（CD-209a-8）：單寫入點——opts 可選 `{ allActresses, matchedActress,
 * currentLightboxActress }`；opts 省略時等同舊行為。候選依序為 paginated 命中（Proxy）→
 * currentLightboxActress（name 相符）→ matchedActress（name 相符）→ allActresses 命中
 * （raw）；經 `rawOf` 取底層去重，已寫過底層跳過。共享底層只經最高優先 Proxy 寫一次；
 * 脫鉤淺拷貝（底層不同）各寫一次；paginated 未命中但 allActresses 命中時寫總表。
 * 新增 `user_rating`（0 合法，用 `in`）、`photo_thumb_url` 衍生（僅在 `'photo_url' in data`
 * 且 target 原有該 key 為 truthy 時設定）。
 */

/**
 * @param {Array<{name: string}>} paginatedActresses 承重陣列（reactive，state-actress.js:17/272）
 * @param {string} name by-name 定位（await 前捕獲值，不可用當下 currentLightboxActress，防中途切走寫錯人）
 * @param {{photo_url?: string, photo_source?: string, auto_focal?: string, crop_mode?: string, user_rating?: number, photo_thumb_url?: string|null}|null|undefined} data
 * @param {{allActresses?: Array<{name: string}>, matchedActress?: {name: string}|null, currentLightboxActress?: {name: string}|null}} [opts]
 */
export const ACTRESS_TEXT_FIELDS = ['name_en', 'birth', 'age', 'height', 'cup', 'bust', 'waist', 'hip', 'hometown', 'hobby', 'nickname', 'blog_url', 'official_url'];

export function syncActressFields(paginatedActresses, name, data, opts) {
    if (!data) return;
    function rawOf(o) {
        if (typeof window === 'undefined') return o;
        if (window.Alpine && typeof window.Alpine.raw === 'function') return window.Alpine.raw(o);
        return o;
        }
    function findByName(list) {
        if (!Array.isArray(list)) return undefined;
        for (var i = 0; i < list.length; i++) {
            if (list[i] && list[i].name === name) return list[i];
            }
        return undefined;
        }
    function writeOne(target) {
        const shownBefore = target.photo_thumb_url || target.photo_url;
        for (const key of ACTRESS_TEXT_FIELDS) if (key in data) target[key] = data[key];
        if ('photo_url' in data) target.photo_url = data.photo_url;
        // 換照片時舊特寫小圖就是舊照片的臉，一併清掉
        if ('photo_url' in data) target.avatar_url = '';
        if ('photo_source' in data) target.photo_source = data.photo_source;
        if ('auto_focal' in data) target.auto_focal = data.auto_focal;
        if ('crop_mode' in data) target.crop_mode = data.crop_mode;
        if ('user_rating' in data) target.user_rating = data.user_rating;
        if ('photo_url' in data && target.photo_thumb_url) {
            if (data.photo_url && data.photo_url.indexOf('/api/actresses/photo/') === 0 && data.photo_url.indexOf('?v=') >= 0) {
                target.photo_thumb_url = _thumbUrlFromPhotoUrl(data.photo_url);
                } else {
                target.photo_thumb_url = null;
                }
            }
        if ('photo_url' in data && (target.photo_thumb_url || target.photo_url) !== shownBefore) {
            if ('_photoError' in target) target._photoError = false;
            if ('_photoLoaded' in target) target._photoLoaded = false;
            }
        }
    if (opts === undefined || opts === null) {
        const idx = paginatedActresses.findIndex((a) => a.name === name);
        if (idx < 0) return;   // 女優已從陣列移除（篩選/刪除）→ 靜默 return，無牆格可更新
        writeOne(paginatedActresses[idx]);
        return;
        }
    var paginatedHit = findByName(paginatedActresses);
    var lightboxHit = (opts.currentLightboxActress && opts.currentLightboxActress.name === name) ? opts.currentLightboxActress : undefined;
    var matchedHit = (opts.matchedActress && opts.matchedActress.name === name) ? opts.matchedActress : undefined;
    var allHit = findByName(opts.allActresses);
    const candidates = [paginatedHit, lightboxHit, matchedHit, allHit];
    var writtenRaws = [];
    var wroteAny = false;
    for (var ci = 0; ci < candidates.length; ci++) {
        var cand = candidates[ci];
        if (cand === undefined || cand === null) continue;
        var raw = rawOf(cand);
        var seen = false;
        for (var wi = 0; wi < writtenRaws.length; wi++) {
            if (writtenRaws[wi] === raw) { seen = true; break; }
            }
        if (seen) continue;
        writtenRaws.push(raw);
        writeOne(cand);
        wroteAny = true;
        }
    if (!wroteAny) return;
}

export function _thumbUrlFromPhotoUrl(photoUrl) {
    return String(photoUrl).replace('/api/actresses/photo/', '/api/actresses/thumb/');
}
