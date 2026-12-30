/**
 * state-return.js — Showcase ESM（230-T4）
 *
 * 回到剛才（同一面牆）。mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */
import { _filteredVideos, _filteredActresses } from '@/showcase/state-base.js';
import { anchorIndex } from '@/shared/place-memory.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
import { sameWork } from './work-versions.js';

function cardTransformY(el) {
    if (!el || el.nodeType !== 1 || typeof window.getComputedStyle !== 'function') return 0;
    const tf = window.getComputedStyle(el).transform;
    if (!tf || tf === 'none') return 0;
    const m = tf.match(/^matrix(3d)?\(([^)]+)\)$/);
    if (!m) return 0;
    const vals = m[2].split(',');
    const y = parseFloat(m[1] ? vals[13] : vals[5]);
    return Number.isFinite(y) ? y : 0;
}

function cardLayoutRect(el) {
    const r = el.getBoundingClientRect();
    const ty = cardTransformY(el);
    return ty ? { top: r.top - ty, height: r.height } : r;
}

export function stateReturn() {
    return {
        _returnHadVideo: false,
        _returnHadActress: false,
        _returnRecVideo: null,
        _returnRecActress: null,
        _returnSeq: 0,

        _returnSync() {
            this._returnHadVideo = this._hasActiveFilterForCurrentTab('video');
            this._returnHadActress = this._hasActiveFilterForCurrentTab('actress');
        },

        _returnVoid() { this._returnSeq++; },

        _returnBefore(wall, opts) {
            this._returnVoid();
            const now = this._hasActiveFilterForCurrentTab(wall);
            const actress = wall === 'actress';
            const had = actress ? this._returnHadActress : this._returnHadVideo;
            if (actress) this._returnHadActress = now;
            else this._returnHadVideo = now;
            if (!had && now) this._returnRecord(wall, opts?.origin ?? null);
            if (had && !now) {
                const rec = actress ? this._returnRecActress : this._returnRecVideo;
                if (actress) this._returnRecActress = null;
                else this._returnRecVideo = null;
                return { type: 'restore', rec };
            }
            if (opts?.toTop && now && window.scrollY > 0) return { type: 'top' };
            return null;
        },

        _returnRecord(wall, origin) {
            const actress = wall === 'actress';
            if (actress !== (this.showFavoriteActresses === true)) return;
            const cards = Array.from(actress ? document.querySelectorAll('.actress-grid > .actress-card') : this._placeCards());
            const rects = this._returnNoHover(() => cards.map((c) => cardLayoutRect(c)));
            if (!rects.some((r) => r.height > 0)) return;
            const list = actress ? this.paginatedActresses : this.paginatedVideos;
            let index;
            let key;
            if (origin == null) {
                index = anchorIndex(rects);
                key = actress ? list[index]?.name : list[index]?.path;
            } else {
                key = origin;
                index = list.findIndex((item) => actress ? item.name === origin : sameWork(item, { path: origin }));
            }
            if (key == null) return;
            const r = rects[index];
            const inView = !!r && r.height > 0 && r.top + r.height > 0 && r.top < window.innerHeight;
            const rec = {
                key,
                top: inView ? r.top : window.innerHeight * 0.2,
                page: actress ? this.actressPage : this.page,
            };
            if (actress) this._returnRecActress = rec;
            else this._returnRecVideo = rec;
        },

        _returnNoHover(fn) {
            const grid = this._getActiveGrid?.();
            const had = grid?.classList?.contains('flip-guard') ?? false;
            if (grid && !had) grid.classList.add('flip-guard');
            try { return fn(); } finally {
                if (grid && !had) grid.classList.remove('flip-guard');
            }
        },

        _returnTurnPage(wall, rec) {
            if (wall === 'actress') {
                const idx = _filteredActresses.findIndex((a) => a.name === rec.key);
                this.actressPage = idx >= 0 ? Math.floor(idx / this._effectiveActressPerPage()) + 1 : rec.page;
                this.updateActressPagination();
                return idx >= 0;
            }
            const perPage = parseInt(this.perPage) || 0;
            const idx = _filteredVideos.findIndex((v) => sameWork(v, { path: rec.key }));
            if (idx >= 0) this.page = perPage > 0 ? Math.floor(idx / perPage) + 1 : 1;
            else this.page = rec.page;
            this.updatePagination();
            return idx >= 0;
        },

        _returnAfter(wall, action) {
            if (!action) return;
            const current = (wall === 'actress') === (this.showFavoriteActresses === true);
            if (action.type === 'top') {
                if (current) {
                    window.scrollTo(0, 0);
                    this._rebaseScrollCollapse?.();
                }
                return;
            }
            const rec = action.rec;
            const found = rec ? this._returnTurnPage(wall, rec) : false;
            if (!current) return;
            const seq = this._returnSeq;
            afterAlpinePatch(() => requestAnimationFrame(() => {
                if (seq !== this._returnSeq) return;
                if (found) {
                    if (wall === 'video' && !this._isPreciseActressMatch) {
                        // 資料卡離場 200ms 後才抽走，scroll anchoring 會把畫面推走一列
                        const hero = document.querySelector('.showcase-grid > .hero-card');
                        if (hero) hero.style.display = 'none';
                    }
                    this._returnNoHover(() => {
                        if (wall === 'actress') {
                            const j = (this.paginatedActresses || []).findIndex((a) => a.name === rec.key);
                            const card = j < 0 ? null : document.querySelectorAll('.actress-grid > .actress-card')[j];
                            this._placeScrollActress(rec.key, rec.top + cardTransformY(card));
                        } else {
                            const j = (this.paginatedVideos || []).findIndex((v) => sameWork(v, { path: rec.key }));
                            const card = j < 0 ? null : this._placeCards()[j];
                            this._placeScroll({ path: rec.key }, rec.top + cardTransformY(card));
                        }
                    });
                } else {
                    window.scrollTo(0, 0);
                }
                this._rebaseScrollCollapse?.();
            }));
        },
    };
}
