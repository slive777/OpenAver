/**
 * state-place.js — Showcase ESM（227d-T1a）
 *
 * 切頁回來停在原位。mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */
import { _filteredVideos, _videosReady, _filteredActresses, _actressesLoaded } from '@/showcase/state-base.js';
import { actressRandomOrder, restoreActressRandomOrder } from '@/showcase/state-actress.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
import { SHOWCASE_PLACE_KEY, readPlace, navigationType, usableShowcasePlace, saveShowcasePlace } from '@/shared/place-memory.js';
import { sameWork } from './work-versions.js';

const CARD_SELECTORS = {
    grid: '.showcase-grid > .av-card-preview:not(.hero-card)',
    table: '.showcase-table-wrapper tbody > tr.table-row-clickable',
    list: '.showcase-list-wrapper li.list-item',
};
const ACTRESS_CARD_SELECTOR = '.actress-grid > .actress-card';

export function statePlace() {
    return {
        _placePending: null,    // 等著放回的紀錄
        _placeArmed: false,     // 放回做完（或沒東西要放）才可寫紀錄
        _placeHold: false,      // 女優牆有錨點待放回：先藏格子（showcase.html 的 place-hold）
        _placeCancelled: false, // 使用者在放回完成前自己動手了：排好的放回一律作廢

        // 呼叫點：restoreState() 之後（此時網址還沒被 _syncPageState 改寫）
        _placeInit() {
            window.addEventListener?.('pagehide', () => this._placeSave());
            if (window.history) window.history.scrollRestoration = 'manual';
            const rec = readPlace(SHOWCASE_PLACE_KEY);
            const actressWall = this.showFavoriteActresses === true;
            const usable = usableShowcasePlace(rec, {
                wall: actressWall ? 'actress' : 'video',
                search: window.location?.search || '',
                random: (actressWall ? this.actressSort : this.sort) === 'random',
                navType: navigationType(),
                referrer: globalThis.document?.referrer || '',
                href: window.location?.href || '',
            });
            this._placePending = usable ? rec : null;
            if (!usable) return;
            // 這幾個值改了不會馬上經過 saveState()（打字有 300ms 延遲、隱藏硬碟走自己的 API）
            for (const key of ['search', 'actressSearch', 'hideUnreachable']) this.$watch?.(key, () => this._placeCancel());
            if (!actressWall) { this._randomSeed = rec.seed; return; }
            // 以下要在第一次 loadActresses() 之前：隨機順序與頁碼
            if (Array.isArray(rec.names)) restoreActressRandomOrder(rec.names);
            this.actressPage = rec.page || 1;
            if (!rec.atTop) {
                this._placeHold = true;
                // 格子最多藏 2 秒：init 中途丟例外、慢的 NAS 資料遲遲不到時，先顯示、不放回
                setTimeout(() => { if (this._placeHold) this._placeCancel(); }, 2000)?.unref?.();
            }
        },

        // 使用者在放回完成前自己翻頁／換條件，以他的操作為準（呼叫點：saveState()，init／retry 不呼叫它）
        _placeCancel() {
            if (!this._placePending && !this._placeHold) return;
            this._placePending = null;
            this._placeHold = false;
            this._placeCancelled = true;
            this._placeArmed = true;
        },

        // 呼叫點：init() 起跑 loadActresses() 後（beforeList=true）與 applyFilterAndSort(true) 後、retry()
        _placeApply(actressLoad, beforeList) {
            if (beforeList && this._placeHold && this.actressSort === 'video_count') return;
            if (!beforeList && !_videosReady) { if (this._placePending) this._placeHold = false; return; }   // 載入失敗：還沒開始放回才解除隱藏、保持待命
            const rec = this._placePending;
            this._placePending = null;
            if (rec && rec.wall === 'actress' && !rec.atTop) {
                Promise.resolve(actressLoad)
                    .then(() => this._placeApplyActress(rec))
                    .catch((e) => { this._placeHold = false; console.error('[Showcase] place restore failed:', e); });
                return;
            }
            if (!rec || rec.wall !== 'video' || this.showFavoriteActresses) { this._placeArmed = true; return; }
            const perPage = parseInt(this.perPage) || 0;
            const anchor = rec.atTop ? null : { path: rec.anchor };
            const idx = anchor ? _filteredVideos.findIndex((v) => sameWork(v, anchor)) : -1;
            if (idx < 0) { this.page = rec.page || 1; this._placeArmed = true; return; }
            this.page = perPage > 0 ? Math.floor(idx / perPage) + 1 : 1;
            afterAlpinePatch(() => requestAnimationFrame(() => {
                this._placeScroll(anchor, rec.top);
                this._placeArmed = true;
            }));
        },

        _placeApplyActress(rec) {
            if (this._placeCancelled) { this._placeHold = false; this._placeArmed = true; return; }
            let idx = -1;
            if (this.showFavoriteActresses && _actressesLoaded) {
                idx = _filteredActresses.findIndex((a) => a.name === rec.anchor);
                if (idx >= 0) this.actressPage = Math.floor(idx / this._effectiveActressPerPage()) + 1;
                this.updateActressPagination();
            }
            if (idx < 0) { this._placeHold = false; this._placeArmed = true; return; }
            afterAlpinePatch(() => requestAnimationFrame(() => {
                try {
                    if (!this._placeCancelled) this._placeScrollActress(rec.anchor, rec.top);
                } finally {
                    this._placeHold = false;
                    this._placeArmed = true;
                }
            }));
        },

        _placeCards() {
            return document.querySelectorAll(CARD_SELECTORS[this.mode] || CARD_SELECTORS.grid);
        },

        _placeScroll(anchor, top) {
            const j = (this.paginatedVideos || []).findIndex((v) => sameWork(v, anchor));
            const card = j < 0 ? null : this._placeCards()[j];
            if (!card) return;
            window.scrollTo({ top: window.scrollY + card.getBoundingClientRect().top - top, behavior: 'instant' });
        },

        _placeScrollActress(name, top) {
            const j = (this.paginatedActresses || []).findIndex((a) => a.name === name);
            const card = j < 0 ? null : document.querySelectorAll(ACTRESS_CARD_SELECTOR)[j];
            if (!card) return;
            window.scrollTo({ top: window.scrollY + card.getBoundingClientRect().top - top, behavior: 'instant' });
        },

        _placeSave() {
            const actressWall = this.showFavoriteActresses === true;
            const cards = actressWall ? document.querySelectorAll(ACTRESS_CARD_SELECTOR) : this._placeCards();
            saveShowcasePlace({
                armed: this._placeArmed === true && (actressWall ? _actressesLoaded : _videosReady),
                actressWall: actressWall,
                search: window.location.search,
                page: actressWall ? this.actressPage : this.page,
                paths: actressWall
                    ? (this.paginatedActresses || []).map((a) => a.name)
                    : (this.paginatedVideos || []).map((v) => v.path),
                rects: Array.from(cards).map((c) => c.getBoundingClientRect()),
                seed: !actressWall && this.sort === 'random' ? this._randomSeed : null,
                names: actressWall && this.actressSort === 'random' ? actressRandomOrder() : null,
            });
        },
    };
}
