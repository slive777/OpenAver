/**
 * state-place.js — Showcase ESM（227d-T1a）
 *
 * 切頁回來停在原位。mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */
import { _filteredVideos, _videosReady } from '@/showcase/state-base.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
import { SHOWCASE_PLACE_KEY, readPlace, navigationType, usableShowcasePlace, saveShowcasePlace } from '@/shared/place-memory.js';
import { sameWork } from './work-versions.js';

const CARD_SELECTORS = {
    grid: '.showcase-grid > .av-card-preview:not(.hero-card)',
    table: '.showcase-table-wrapper tbody > tr.table-row-clickable',
    list: '.showcase-list-wrapper li.list-item',
};

export function statePlace() {
    return {
        _placePending: null,    // 等著放回的紀錄
        _placeArmed: false,     // 放回做完（或沒東西要放）才可寫紀錄

        // 呼叫點：restoreState() 之後（此時網址還沒被 _syncPageState 改寫）
        _placeInit() {
            window.addEventListener?.('pagehide', () => this._placeSave());
            if (window.history) window.history.scrollRestoration = 'manual';
            const rec = readPlace(SHOWCASE_PLACE_KEY);
            const usable = usableShowcasePlace(rec, {
                wall: this.showFavoriteActresses ? 'actress' : 'video',
                search: window.location?.search || '',
                random: this.sort === 'random',
                navType: navigationType(),
                referrer: globalThis.document?.referrer || '',
                href: window.location?.href || '',
            });
            this._placePending = usable ? rec : null;
        },

        // 呼叫點：applyFilterAndSort(true) 之後、updatePagination() 之前
        _placeApply() {
            if (!_videosReady) return;          // 載入失敗：保持待命，retry() 會再呼叫
            const rec = this._placePending;
            this._placePending = null;
            if (!rec || this.showFavoriteActresses || this.sort === 'random') { this._placeArmed = true; return; }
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

        _placeCards() {
            return document.querySelectorAll(CARD_SELECTORS[this.mode] || CARD_SELECTORS.grid);
        },

        _placeScroll(anchor, top) {
            const j = (this.paginatedVideos || []).findIndex((v) => sameWork(v, anchor));
            const card = j < 0 ? null : this._placeCards()[j];
            if (!card) return;
            window.scrollTo({ top: window.scrollY + card.getBoundingClientRect().top - top, behavior: 'instant' });
        },

        _placeSave() {
            const actressWall = this.showFavoriteActresses === true;
            const cards = actressWall ? [] : Array.from(this._placeCards());
            saveShowcasePlace({
                armed: this._placeArmed === true && _videosReady,
                actressWall: actressWall,
                random: this.sort === 'random',
                search: window.location.search,
                page: this.page,
                paths: (this.paginatedVideos || []).map((v) => v.path),
                rects: cards.map((c) => c.getBoundingClientRect()),
            });
        },
    };
}
