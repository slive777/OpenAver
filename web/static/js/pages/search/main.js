import { searchStateBase }        from '@/search/state/base.js';
import { searchStatePersistence } from '@/search/state/persistence.js';
import { searchStateSearchFlow }  from '@/search/state/search-flow.js';
import { searchStateNavigation }  from '@/search/state/navigation.js';
import { searchStateBatch }       from '@/search/state/batch.js';
import { searchStateResultCard }  from '@/search/state/result-card.js';
import { searchStateFileList }    from '@/search/state/file-list.js';
import { searchStateGridMode }    from '@/search/state/grid-mode.js';
import { searchStateAdvancedPicker } from '@/search/state/advanced-picker.js';
import { rescrapeState }           from '@/shared/state-rescrape.js';
import { sampleGalleryState } from '@/shared/state-sample-gallery.js';
import { lbxStillsState } from '@/shared/state-lbx-stills.js';
import { createStillsLoader } from '@/shared/lbx-stills.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
import { LIGHTBOX_ROOT_SELECTOR, WISHLIST_LIGHTBOX_ROOT_SELECTOR } from '@/shared/lightbox-flow.js';
import { browseDirState }          from '@/shared/state-browse-dir.js';
import { toastState }              from '@/shared/state-toast.js';
import { searchStateWishlist }    from '@/search/state/wishlist.js';
import { searchStateEmptyExplainer } from '@/search/state/empty-explainer.js';
import { searchStateMakerLatest }    from '@/search/state/maker-latest.js';
import { searchStateBlankCard }      from '@/search/state/blank-card.js';
import { searchStateImageSearch }    from '@/search/state/image-search.js';
import { searchStateLbxView } from '@/search/state/lbx-view.js';
import { searchStateLbxFavs } from '@/search/state/lbx-favs.js';
import { stateLightboxPop } from '@/showcase/state-lightbox-pop.js';
import { stateLightboxFit } from '@/showcase/state-lightbox-fit.js';
import { stateLightboxApFit } from '@/showcase/state-lightbox-apfit.js';
import { mergeState }              from '@/shared/merge-state.js';
import { dragKindOf }              from '@/search/image-search-rules.js';
import { recentSearchState }       from '@/shared/state-recent-search.js';
import { SEARCH_PLACE_KEY, readPlace, navigationType, usableSearchPlace, saveSearchPlace } from '@/shared/place-memory.js';

let _dragTimeoutHandle = null;

// TASK-138-T3（CD-A2）：逾時門檻需 > 瀏覽器原生 dragover 心跳間隔（WHATWG 規範值 350ms）。
// 目前實測值與安全餘裕見 plan-138.md「CD-A2」。兩頁常數值與本注解必須逐字相同（CD-A5）。
// 必須 export——測試要 import 這個常數本身去驅動 mock.timers.tick()，不得在測試檔裡另抄一份數字。
export const DRAG_OVERLAY_TIMEOUT_MS = 1200; // 待 T3 實測覆核（見「驗證方式」CD-A2 量測步驟）

export function searchPage() {
    return mergeState(
        searchStateBase(),
        searchStatePersistence(),
        searchStateSearchFlow(),
        searchStateNavigation(),
        searchStateBatch(),
        searchStateResultCard(),
        searchStateFileList(),
        searchStateGridMode(),
        sampleGalleryState(),
        lbxStillsState({
            key: s => s.lbxViewKey(),
            isOpen: s => s.lbxOwner() === 'wishlist' ? s.wishlistLightboxOpen === true : s.lightboxOpen === true,
            urls: s => s.lbxSampleUrls(),
            coverUrl: s => {
                if (s.lbxOwner() !== 'wishlist') return s.lbBaseSrc();
                const number = s.currentWishlistLightboxItem()?.number;
                return number ? `/api/wishlist/cover?number=${encodeURIComponent(number)}` : '';
            },
            root: s => document.querySelector(s.lbxOwner() === 'wishlist' ? WISHLIST_LIGHTBOX_ROOT_SELECTOR : LIGHTBOX_ROOT_SELECTOR)?.querySelector('.lightbox-content'),
            coverAr: s => s.lbxOwner() === 'wishlist' ? undefined : window.LbxStillsMotion?.readCoverAr?.(document.querySelector(LIGHTBOX_ROOT_SELECTOR)?.querySelector('.lightbox-content')),
            rail: strip => strip.querySelector('.lbx-stills-rail'),
            legacyOpen: (s, urls) => s.openSampleGallery(urls, 0),
            motion: window.LbxStillsMotion?.create({ createStillsLoader, afterAlpinePatch }),
        }),
        searchStateAdvancedPicker(),
        rescrapeState(),
        browseDirState(),
        toastState(),
        searchStateWishlist(),
        searchStateEmptyExplainer(),
        searchStateMakerLatest(),
        searchStateBlankCard(),
        searchStateImageSearch(),
        searchStateLbxView(),
        searchStateLbxFavs(),
        recentSearchState({
            getText: (s) => s.searchQuery,
            pick: (s, w) => {
                const go = () => { s.searchQuery = w; s.doSearch(w); };
                if (s._askBeforeLeavingList?.(go)) return;
                go();
            },
            isBlocked: (s) => s.imgThumbSrc !== '',
        }),
        stateLightboxPop({
            getVideo: (s) => s.lbxView(),
            avatarClick: () => {},
            metaRef: (s) => (s.lbxOwner() === 'wishlist' ? 'lbxMetaW' : 'lbxMeta'),
            hostRef: (s) => (s.lbxOwner() === 'wishlist' ? 'lbxPopHostW' : 'lbxPopHost'),
        }),
        stateLightboxFit(),
        stateLightboxApFit(),
        {
            // ===== 頁面組裝層 lifecycle（從 state/index.js 搬移）=====
            _armDragHeartbeat(e) {
                if (!e.dataTransfer.types.includes('Files')) return;
                if (!this.dragActive) this.dragActive = true;   // CD-A4：值沒變就不寫
                const hint = typeof window.pywebview === 'undefined' && dragKindOf(e.dataTransfer.items) === 'image';
                if (this.imgSearchDragHint !== hint) this.imgSearchDragHint = hint;
                clearTimeout(_dragTimeoutHandle);
                _dragTimeoutHandle = setTimeout(() => this._onDragTimeout(), DRAG_OVERLAY_TIMEOUT_MS);
            },

            _onDragTimeout() {
                if (this.dragActive) this.dragActive = false;   // CD-A4
                if (this.imgSearchDragHint) this.imgSearchDragHint = false;
                _dragTimeoutHandle = null;
            },

            _onDrop(e) {
                clearTimeout(_dragTimeoutHandle);
                _dragTimeoutHandle = null;
                if (this.dragActive) this.dragActive = false;
                if (this.imgSearchDragHint) this.imgSearchDragHint = false;
                // 圖片分流在 pywebview 判斷之前；非圖片回 false 落入原流程
                if (this.imgSearchOnDropFiles(e.dataTransfer?.files)) return;
                if (typeof window.pywebview === 'undefined') {
                    this.handleFileDrop(e.dataTransfer.files);
                }
            },

            _initDragEvents() {
                document.addEventListener('dragover', (e) => {
                    e.preventDefault();
                    this._armDragHeartbeat(e);
                });
                document.addEventListener('drop', (e) => {
                    e.preventDefault();
                    this._onDrop(e);
                });
            },

            // ===== 227d：結果格牆回到原位 =====
            _placeArmed: false,     // 放回做完（或沒東西要放）才可寫紀錄

            // 目前結果格牆是哪一批；不在格牆、或分不出（以圖搜番號）回 ''
            _placeWallQuery() {
                const onWall = this.pageState === 'result' && this.listMode === 'search' && this.displayMode === 'grid';
                if (!onWall) return '';
                const maker = this.activeMaker()?.key;
                if (maker) return `maker:${maker}`;
                return this.currentQuery ? `q:${this.currentQuery}` : '';
            },

            _placeCards() {
                return document.querySelectorAll('.search-grid > .av-card-preview[data-slot]');
            },

            // 只有停在記得住的結果格牆才由本頁接管捲動；其他畫面還給瀏覽器的原生還原
            _placeTakeScroll() {
                if (window.history) window.history.scrollRestoration = this._placeWallQuery() ? 'manual' : 'auto';
            },

            // 呼叫點：restoreState() 之後、init 的下一個 await 之前
            _placeInit() {
                window.addEventListener?.('pagehide', () => this._placeSave());
                this._placeTakeScroll();
                const rec = readPlace(SEARCH_PLACE_KEY);
                const usable = usableSearchPlace(rec, {
                    query: this._placeWallQuery(),
                    navType: navigationType(),
                    referrer: globalThis.document?.referrer || '',
                    href: window.location?.href || '',
                });
                if (!usable) { this._placeArmed = true; return; }
                afterAlpinePatch(() => requestAnimationFrame(() => {
                    const card = this._placeCards()[rec.index];
                    if (card) window.scrollTo({ top: window.scrollY + card.getBoundingClientRect().top - rec.top, behavior: 'instant' });
                    this._placeArmed = true;
                }));
            },

            _placeSave() {
                this._placeTakeScroll();
                const query = this._placeWallQuery();
                saveSearchPlace({
                    armed: this._placeArmed === true,
                    query: query,
                    rects: query ? Array.from(this._placeCards()).map((c) => c.getBoundingClientRect()) : [],
                });
            },

            // ===== Lifecycle =====
            async init() {
                // 1. 載入應用設定
                await this.loadAppConfig();

                // 2. 載入來源配置（供版本切換用）
                if (window.SearchUI?.loadSourceConfig) {
                    await window.SearchUI.loadSourceConfig();
                }

                // 3. 還原 sessionStorage 狀態
                this.restoreState();
                this._placeInit();          // 227d：結果牆放回（要排在下面任何 await 之前）
                this.loadMakerCapsules();   // 不 await：吞錯在方法內，膠囊晚到不擋 init
                this.loadRecentActressCapsule();   // 同上（184）

                // 4. 載入書籤數量（badge；失敗不擋後續 init）
                await this.loadWishlistCount();

                // 5. 建立拖拽事件（從 init.js 搬移）
                this._initDragEvents();

                // 6. Watch state 變化並自動儲存
                this.setupAutoSave();
                window.addEventListener?.('pagehide', () => this.stopScrapeAll?.());

                // 7. 接入 page lifecycle（取代 cleanupSearchBeforeLeave + beforeunload）
                if (window.__registerPage) {
                    window.__registerPage({
                        beforeLeave: () => {
                            // 227b CD-11：只有批次整理中才問（離開後整理迴圈就停了）；批次搜尋中不問
                            // eslint-disable-next-line no-alert -- organize page-leave confirm, same pattern as scanner, reviewed 2026-12-23
                            if (this.isScrapeAllProcessing && !confirm(window.t('scanner.leave_warning.confirm', { message: window.t('search.leave_warning.organizing') }))) return false;
                            this.saveState();
                            return true;
                        },
                        onBeforeUnload: () => {
                            this.saveState();
                            return this.isScrapeAllProcessing ? window.t('search.leave_warning.organizing') : null;
                        },
                        cleanup: () => {
                            this.stopScrapeAll?.();
                            this.cleanupForNavigation();  // 關 SSE + abort fallback + requestId++
                            this.imgSearchCleanup();      // 193：圖片查詢／逐部查詢中止、object URL 回收
                            this._lightboxGeneration++;   // B19: invalidate pending $nextTick lightbox callbacks
                            if (this.lightboxCloseTimer) {
                                clearTimeout(this.lightboxCloseTimer);
                                this.lightboxCloseTimer = null;
                            }
                            // T2(40b): 移除 window listeners
                            if (this._pywebviewFilesHandler) {
                                window.removeEventListener('pywebview-files', this._pywebviewFilesHandler);
                            }
                            if (this._resizeHandler) {
                                window.removeEventListener('resize', this._resizeHandler);
                            }
                        }
                    });
                }

                // 8. T1d: 監聽 pywebview-files 事件
                this._pywebviewFilesHandler = async (e) => { await this.setFileList(e.detail.paths); };
                window.addEventListener('pywebview-files', this._pywebviewFilesHandler);

                // 9. Issue-2: resize / 導航時更新封面高度 CSS variable
                this._resizeHandler = () => this._updateCoverHeight();
                window.addEventListener('resize', this._resizeHandler);
                this.$watch('currentIndex', () => {
                    this.$nextTick(() => this._updateCoverHeight());
                });
                this.$watch('searchResults', () => {
                    this._setTimer('updateCoverHeight', () => this._updateCoverHeight(), 500);
                });
                this.$watch(() => this.lbxViewKey(), () => {
                    this.lbxPopClose?.({ immediate: true });
                    this.lbxMetaToTop?.();
                });
                this.$watch(() => this.lbxViewKey(), () => {
                    this._refreshLbActorAges?.();
                });
            },
        }
    );
}

document.addEventListener('alpine:init', () => {
    Alpine.data('searchPage', searchPage);
});
