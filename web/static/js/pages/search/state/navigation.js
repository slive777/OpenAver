/**
 * SearchState - Navigation Mixin
 * 包含：導航邏輯（navigate, loadMore, handleKeydown）
 */
import { detectSwipe } from '@/shared/swipe.js';
import { isHorizontalWheel, isVerticalWheel, createWheelNav } from '@/shared/wheel-nav.js';
import { shouldYieldVerticalWheel } from '@/shared/lbx-wheel.js';
import { buildSearchUrl, MAKER_PAGE_SIZE } from '@/search/search-url.js';

// 排除清單容器（橫向捲動列表/表格）：命中即整條 wheel handler 提早 return，
// 讓原生橫向捲動不受影響（見 TASK-102d-T1.md「技術要點」排除清單段）。
const WHEEL_EXCLUDE_SELECTOR = '.sample-strip, .sg-thumbs, .picker-candidates-grid, .table-scroll-container, .overflow-x-auto';

export function searchStateNavigation() {
    // 三個獨立累積器（Search Detail / Search 劇照 / Search Lightbox）——各自閉包狀態，
    // 避免不同 UI 分支的冷卻窗互相干擾（見 wheel-nav.js 頂部說明）。
    const wheelNavDetail = createWheelNav();
    const wheelNavSampleGallery = createWheelNav();
    const wheelNavLightbox = createWheelNav();
    // 102d P2b（owner 拍板 2026-07-19）：overlay 垂直滾輪＝上/下一張。獨立軸別累積器
    // （sample gallery / lightbox 各自水平+垂直兩個實例）。Search detail 絕對不碰
    // （spec 明文：垂直滾輪＝捲頁面），故無 wheelNavDetailV。
    const wheelNavSampleGalleryV = createWheelNav({ axis: 'vertical' });
    const wheelNavLightboxV = createWheelNav({ axis: 'vertical' });
    const wheelNavWishlistLightbox = createWheelNav();
    const wheelNavWishlistLightboxV = createWheelNav({ axis: 'vertical' });

    return {
    // ===== Navigation Methods =====

    /**
     * 預載下幾張圖片（從 ui.js 搬移）
     */
    preloadImages(startIndex, count = 5) {
        if (this.displayMode !== 'detail') return;
        for (let i = startIndex; i < Math.min(startIndex + count, this.searchResults.length); i++) {
            // TASK-113c-T3b: preview_cover_url 優先（破圖修復），FE-JS-01 || fallback
            const result = this.searchResults[i];
            const cover = result?.preview_cover_url || result?.cover;
            if (cover) {
                const img = new Image();
                img.src = `/api/proxy-image?url=${encodeURIComponent(cover)}`;
            }
        }
    },

    /**
     * TASK-106 Option C Part 2/3：重置未確認的編輯 buffer（純狀態，不碰 DOM）。
     * 不再由呼叫端散落各處主動呼叫（舊版 navigate/switchToFile/search-flow/advanced-picker
     * 各自呼叫的方式既 over-applied——no-op 重選也會誤清編輯——又 under-applied——scrapeAll
     * loop、grid/lightbox 切候選都繞過，且 3 處 search 完成的 reset 漏了 editingActors）。
     * 現在唯一呼叫端是 persistence.js watchPendingEdits 的 `$watch`（候選位置真的改變才觸發，
     * 見該檔案註解）。真正的資料安全保證不是這個方法本身，是 result-card.js
     * confirmEditTitle/confirmEditChineseTitle/confirmEditActors 開頭的 identity guard
     * （current() !== 開編輯當下捕獲的候選參照就擋下寫入）——本方法只清 UI flag，
     * 慢觸發/漏觸發都不會寫壞資料。
     * 比照 result-card.js 既有 cancelEditX 慣例，只清 editingX，不清 editedXValue。
     */
    _resetPendingEdits() {
        this.editingTitle = false;
        this.editingChineseTitle = false;
        this.editingActors = false;
        this.editingNumber = false;
        this.editingMaker = false;
        this.addingTag = false;
    },

    /**
     * 導航到相對位置
     * @param {number} delta - 偏移量（-1 = 上一個，1 = 下一個）
     */
    async navigate(delta) {
        // T8: nav-btn 點擊觸發 navigate 時，自動關閉 Sample Gallery
        if (this.sampleGalleryOpen) this.closeSampleGallery();

        let newIndex = this.currentIndex + delta;

        // U11b: skip _failed items (C30)
        while (newIndex >= 0 && newIndex < this.searchResults.length && this.searchResults[newIndex]._failed) {
            newIndex += delta;
        }

        // 往左且已在第一個 → 切換到上一個檔案
        if (delta < 0 && newIndex < 0) {
            if (this.currentFileIndex > 0) {
                this.switchToFile(this.currentFileIndex - 1, 'last', false, false, { manual: true });
            }
            return;
        }

        // 往右且到最後一個
        if (delta > 0 && newIndex >= this.searchResults.length) {
            if (this.hasMoreResults && !this.isLoadingMore && this.listMode !== 'file') {
                const result = await this.loadMore('detail');
                if (!result || result.loadedCount === 0) return;
                // C17 state-first：先改 index，再 $nextTick 播動畫
                this.currentIndex = result.oldLength;
                this.$nextTick(() => {
                    var el = document.querySelector('.av-card-full');
                    window.SearchAnimations?.playSlideIn?.(el, 'next');
                });
                return;
            }
            if (this.currentFileIndex < this.fileList.length - 1) {
                this.switchToFile(this.currentFileIndex + 1, 'first', false, false, { manual: true });
                return;
            }
            return;
        }

        // 正常範圍內導航
        if (newIndex >= 0 && newIndex < this.searchResults.length) {
            // C18: interrupt 舊動畫（不用 isNavigating lock，每次按鍵都立即回應）
            var detailEl = document.querySelector('.av-card-full');
            if (typeof gsap !== 'undefined' && detailEl) {
                gsap.killTweensOf(detailEl);
            }

            // State change（Alpine re-render）
            this.currentIndex = newIndex;

            // TASK-106 Option C：編輯 buffer 的 reset 不再由這裡主動呼叫，改由
            // persistence.js watchPendingEdits 的 `$watch` 在偵測到候選位置改變時觸發
            // （見該檔案 + _resetPendingEdits 註解）。

            // U8b: reset cover state on navigation
            this._resetCoverState();

            // U5: fire-and-forget slide-in 動畫（$nextTick 確保 Alpine patch 新內容後再動畫，C17 一致）
            var direction = delta > 0 ? 'next' : 'prev';
            this.$nextTick(() => {
                var el = document.querySelector('.av-card-full');
                window.SearchAnimations?.playSlideIn?.(el, direction);
            });

            this.preloadImages(this.currentIndex + 1, 3);
        }
    },

    // ==================== Detail Cover Swipe (81c-T4) ====================

    _dtTouchStart(e) {
        if (e.touches && e.touches.length > 0) {
            this._dtTouchStartX = e.touches[0].clientX;
            this._dtTouchStartY = e.touches[0].clientY;
        }
    },

    _dtTouchEnd(e) {
        if (this._dtTouchStartX === null) return;
        var endX = e.changedTouches && e.changedTouches.length > 0
            ? e.changedTouches[0].clientX
            : null;
        var endY = e.changedTouches && e.changedTouches.length > 0
            ? e.changedTouches[0].clientY
            : null;
        if (endX === null || endY === null) {
            this._dtTouchStartX = null;
            this._dtTouchStartY = null;
            return;
        }
        // 攔截短路串（比照 handleKeydown detail 路徑前置條件，僅 3 條）
        if (this.rescrapeOpen) {          // 比照 navigation.js handleKeydown rescrape gate
            this._dtTouchStartX = null; this._dtTouchStartY = null; return;
        }
        if (this.sampleGalleryOpen) {     // 劇照由 _sgTouchEnd 處理（sibling 容器）
            this._dtTouchStartX = null; this._dtTouchStartY = null; return;
        }
        if (this.displayMode !== 'detail') {  // 比照 handleKeydown detail gate
            this._dtTouchStartX = null; this._dtTouchStartY = null; return;
        }
        var dir = detectSwipe(this._dtTouchStartX, this._dtTouchStartY, endX, endY, 50);
        this._dtTouchStartX = null;
        this._dtTouchStartY = null;
        // CD-3 直呼 navigate（CD-4 方向；無女優分流、無 wrap，邊界由 navigate 內部處理）
        if (dir === 'left') {             // 左滑 → 下一
            this.navigate(1);             // async，fire-and-forget，不 await
        } else if (dir === 'right') {     // 右滑 → 上一
            this.navigate(-1);
        }
    },

    // ==================== End Detail Cover Swipe ====================

    /**
     * 載入更多結果
     * @param {string} trigger - 呼叫入口（'detail' | 'grid' | 'lightbox'），預設 'detail'
     * @returns {{ loadedCount: number, oldLength: number }|null}
     */
    async loadMore(trigger = 'detail') {
        if (this.listMode !== 'search') return null;
        if (this.isLoadingMore || !this.hasMoreResults || (!this.currentQuery && !this.activeMaker())) return null;

        this.isLoadingMore = true;
        const oldLength = this.searchResults.length;
        const maker = this.activeMaker();
        const newOffset = this.currentOffset + (this.activeMaker() ? MAKER_PAGE_SIZE : this.PAGE_SIZE);
        const rid = this.requestId;
        const loadMoreSignal = this._getAbortSignal('loadMore');

        try {
            const url = buildSearchUrl({ query: this.currentQuery, maker, offset: newOffset, limit: maker ? undefined : this.PAGE_SIZE, cursor: this.currentCursor, manual: true });
            const response = await fetch(url, { signal: loadMoreSignal });
            const data = await response.json();

            // 世代守衛：換搜尋／取消／清除都會遞增 requestId；舊請求晚到不改任何 state
            if (rid !== this.requestId) return null;

            if (response.ok && data.success && data.data && data.data.length > 0) {
                const loadedCount = data.data.length;
                this.searchResults = this.searchResults.concat(data.data);
                this.currentOffset = newOffset;
                this.hasMoreResults = data.has_more;
                this.currentCursor = data.cursor ?? null;  // 175d：token 每頁更新；成功但沒給 ⇒ null（I-F1）。在 rid 守衛之後，晚到回應不得覆寫
                this._resetCoverState();

                this.preloadImages(oldLength + 1, 5);

                // T4: Load more 後查詢本地狀態
                this.checkLocalStatus(this.searchResults);

                // 不動 currentIndex — 由呼叫端根據 trigger 自行處理
                return { loadedCount, oldLength };
            } else {
                this.hasMoreResults = false;
                return null;
            }
        } catch (err) {
            if (err.name === 'AbortError') return null;  // T4.3: 靜默忽略取消
            console.error('載入更多失敗:', err);
            return null;
        } finally {
            this.isLoadingMore = false;
            this._clearAbort('loadMore', loadMoreSignal);  // T4.3: 操作完成清除 registry（比對 signal 避免刪掉新請求）
        }
    },

    /**
     * T3a: Grid 按鈕入口 — await loadMore 後播 append cascade 動畫
     * 不動 currentIndex（保留用戶目前選取）
     */
    async gridLoadMore() {
        const result = await this.loadMore('grid');
        if (!result || result.loadedCount === 0) return;
        // Grid: 不動 currentIndex — 保留用戶目前選取
        this.$nextTick(() => {
            const gridEl = document.querySelector('.search-grid');
            if (!gridEl) return;
            const newCards = Array.from(gridEl.querySelectorAll('[data-slot]'))
                .filter(el => parseInt(el.getAttribute('data-slot'), 10) >= result.oldLength);
            window.SearchAnimations?.playAppendCascade?.(newCards);
        });
    },

    /**
     * 處理鍵盤導航
     * @param {KeyboardEvent} event - 鍵盤事件
     */
    handleKeydown(event) {
        // 忽略焦點在可編輯欄位時的按鍵（搜尋框／標題·中文·演員編輯 input·textarea／date input／番號 input）——
        // 箭頭鍵須留給游標移動，不可冒泡觸發候選/檔切換（否則候選位置改變會連帶觸發
        // persistence.js 的 $watch → _resetPendingEdits() 清掉未確認編輯）。
        const ae = document.activeElement;
        if (ae && (ae.tagName === 'INPUT' || ae.tagName === 'TEXTAREA' || ae.tagName === 'SELECT' || ae.isContentEditable)) return;

        // rescrape 彈窗開啟時鎖所有快捷鍵（番號 input 可編輯，箭頭鍵須留給游標；
        // Escape 由 _rescrape_modal 的 @keydown.escape.window 自理，不在此重複關閉）
        if (this.rescrapeOpen) return;
        if (this.scrapeConfirm?.open) return;

        // T8: Sample Gallery 鍵盤導航（最高優先：gallery 疊在 lightbox 之上，ESC 先關 gallery）
        if (this.sampleGalleryOpen) {
            if (event.key === 'Escape') {
                event.preventDefault();
                this.closeSampleGallery();
                return;
            }
            if (event.key === 'ArrowLeft') {
                event.preventDefault();
                this.prevSampleGallery();
                return;
            }
            if (event.key === 'ArrowRight') {
                event.preventDefault();
                this.nextSampleGallery();
                return;
            }
            return;
        }

        // TASK-140-T11b: 書籤燈箱鍵盤導航（sampleGalleryOpen 已排除後處理；插在 lightboxOpen
        // 之前——書籤燈箱與搜尋燈箱互斥，放前面避免兩者都意外開著時誤觸
        // prevLightboxVideo/nextLightboxVideo，見 gotcha FE-ALPINE-04）
        if (this.wishlistLightboxOpen) {
            if (event.key === 'Escape') {
                if (this.lbxPop) {
                    event.preventDefault();
                    this.lbxPopClose({ restoreFocus: true });
                    return;
                }
                if (this.lbxStillsActive?.()) {
                    event.preventDefault();
                    this.lbxStillsExit();
                    return;
                }
                event.preventDefault();
                this.closeWishlistLightbox();
                return;
            }
            if (event.key === 'ArrowLeft') {
                event.preventDefault();
                if (this.lbxStillsActive?.()) this.lbxStillsPrev();
                else this.prevWishlistLightbox();
                return;
            }
            if (event.key === 'ArrowRight') {
                event.preventDefault();
                if (this.lbxStillsActive?.()) this.lbxStillsNext();
                else this.nextWishlistLightbox();
                return;
            }
            return;
        }

        // T2a: Lightbox 鍵盤導航（sampleGalleryOpen 已排除後處理）
        if (this.lightboxOpen) {
            if (event.key === 'Escape') {
                if (this.lbxPop) { event.preventDefault(); this.lbxPopClose({ restoreFocus: true }); return; }
                if (this.lbxStillsActive?.()) { event.preventDefault(); this.lbxStillsExit(); return; }
                event.preventDefault();
                this.closeLightbox();  // closeLightbox handles kill + cleanup + generation++
                return;
            }
            if (event.key === 'ArrowLeft') {
                event.preventDefault();
                if (this.lbxStillsActive?.()) this.lbxStillsPrev();
                else this.prevLightboxVideo();
                return;
            }
            if (event.key === 'ArrowRight') {
                event.preventDefault();
                if (this.lbxStillsActive?.()) this.lbxStillsNext();
                else this.nextLightboxVideo();
                return;
            }
        }

        // Detail 模式導航（Grid 模式不觸發）
        if (this.displayMode !== 'detail') return;

        if (event.key === 'ArrowLeft') {
            event.preventDefault();
            this.navigate(-1);
        } else if (event.key === 'ArrowRight') {
            event.preventDefault();
            this.navigate(1);
        }
    },

    /**
     * 滑鼠橫向滾輪導航（TASK-102d-T1，接線 ①②③）。
     * 單一進入點（`@wheel` 掛在 `.search-container` 根節點，非 passive），內部逐條 if
     * 分流——guard chain 優先序逐條比照 `handleKeydown`（rescrapeOpen → sampleGalleryOpen →
     * lightboxOpen → displayMode），不得拆成多層各自綁定（Opus 審核註記 #2）。
     * @param {WheelEvent} event
     */
    handleWheel(event) {
        // Opus 審核註記 #1：非 passive 監聽器每個 tick 都同步等 handler 跑完，
        // 第一行必須是純數值方向判斷，DOM 走訪（closest）排在其後。
        // 102d P2b（owner 拍板 2026-07-19）：軸向化——horizontal/vertical 互斥判斷，
        // |dx|===|dy|（含 0,0）兩者皆 false，視為無方向意圖，不處理。
        const horizontal = isHorizontalWheel(event.deltaX, event.deltaY);
        const vertical = !horizontal && isVerticalWheel(event.deltaX, event.deltaY);
        if (!horizontal && !vertical) return;

        // overlay 判斷（純布林讀取，無 DOM 走訪，維持 Opus #1 效能要求）：只有
        // sample gallery / lightbox 這兩種「垂直捲動無意義的全螢幕 overlay」吃垂直滾輪。
        // Search detail 頁垂直捲動＝捲頁面（spec 明文絕對不碰）——非 overlay 狀態下垂直
        // 滾輪在此零成本早退，不觸發 closest()/feed()，效能特性與 102d-T1 原版一致。
        const isOverlay = this.sampleGalleryOpen || this.wishlistLightboxOpen || this.lightboxOpen;
        if (vertical && !isOverlay) return;

        // 排除清單容器：原生橫向捲動優先，不吃導航。
        if (event.target.closest(WHEEL_EXCLUDE_SELECTOR)) return;
        // overlay 內可垂直捲動的子容器（metadata 面板）：垂直滾輪交還原生捲動。
        if (vertical && shouldYieldVerticalWheel(event.target)) return;

        // rescrape 彈窗開啟時鎖所有快捷輸入（比照 handleKeydown）
        if (this.rescrapeOpen) return;
        if (this.scrapeConfirm?.open) return;

        // 水平方向映射（owner 拍板，Opus 審核修正）：滾輪是「方向指令」隱喻（同 ArrowLeft/
        // ArrowRight/scrollbar），不是觸控 detectSwipe 的「拖內容」隱喻——刻意與
        // detectSwipe 的 dX<0→'left'→next 相反。往右撥（deltaX>0，util 回呼 onRight）
        // 對應 ArrowRight 路徑（next）；往左撥（deltaX<0，onLeft）對應 ArrowLeft 路徑（prev）。
        // 不要「統一」回 swipe 那套映射。
        // 垂直方向映射（102d P2b，owner 拍板 2026-07-19）：圖片瀏覽器慣例——滾下
        // （deltaY>0，onDown）＝下一張；滾上（deltaY<0，onUp）＝上一張。

        // ② Search 劇照（最高優先：gallery 疊在 lightbox 之上）
        if (this.sampleGalleryOpen) {
            if (horizontal) {
                const triggered = wheelNavSampleGallery.feed(event, {
                    onLeft: () => this.prevSampleGallery(),
                    onRight: () => this.nextSampleGallery(),
                });
                if (triggered) event.preventDefault();
            } else {
                // Codex P2（102d 三審）：overlay 垂直分支一律 preventDefault，未達門檻的
                // sub-threshold tick 也吞——search lightbox/sample gallery 沒有 body-lock，
                // 漏一 tick 給底層頁面就會被 Firefox LINE-mode delta（3 行正規化 72px<80
                // 門檻）捲走，overlay 關閉後頁面位置已改變。水平分支刻意不比照（見下方
                // wheelNavSampleGallery/wheelNavLightbox 分支，未觸發不擋)。
                wheelNavSampleGalleryV.feed(event, {
                    onUp: () => this.prevSampleGallery(),
                    onDown: () => this.nextSampleGallery(),
                });
                event.preventDefault();
            }
            return;
        }

        if (this.lbxStillsActive?.()) { this.lbxStillsWheel(event, horizontal); return; }

        // TASK-140-T11b: 書籤燈箱滾輪導航（sampleGalleryOpen 已排除後處理；插在 lightboxOpen
        // 之前，理由同 handleKeydown）
        if (this.wishlistLightboxOpen) {
            if (horizontal) {
                const triggered = wheelNavWishlistLightbox.feed(event, {
                    onLeft: () => this.prevWishlistLightbox(),
                    onRight: () => this.nextWishlistLightbox(),
                });
                if (triggered) event.preventDefault();
            } else {
                // Codex 102d 三審 P2：同上（見 sample gallery 垂直分支註解），overlay 垂直
                // 分支一律 preventDefault，未達門檻的 sub-threshold tick 也吞。
                wheelNavWishlistLightboxV.feed(event, {
                    onUp: () => this.prevWishlistLightbox(),
                    onDown: () => this.nextWishlistLightbox(),
                });
                event.preventDefault();
            }
            return;
        }

        // ③ Search Lightbox（sampleGalleryOpen 已排除後處理）
        if (this.lightboxOpen) {
            if (horizontal) {
                const triggered = wheelNavLightbox.feed(event, {
                    onLeft: () => this.prevLightboxVideo(),
                    onRight: () => this.nextLightboxVideo(),
                });
                if (triggered) event.preventDefault();
            } else {
                // Codex P2：同上，overlay 垂直分支一律 preventDefault（見 sample gallery
                // 垂直分支註解）。
                wheelNavLightboxV.feed(event, {
                    onUp: () => this.prevLightboxVideo(),
                    onDown: () => this.nextLightboxVideo(),
                });
                event.preventDefault();
            }
            return;
        }

        // ① Detail 模式導航（Grid 模式不觸發，比照 handleKeydown）。vertical 已在頂端
        // isOverlay 早退排除（此處恆為 horizontal，`if (!horizontal) return;` 僅作結構性
        // 防呆，非預期執行路徑）。
        if (!horizontal) return;
        if (this.displayMode !== 'detail') return;

        const triggered = wheelNavDetail.feed(event, {
            onLeft: () => this.navigate(-1),
            onRight: () => this.navigate(1),
        });
        if (triggered) event.preventDefault();
    }
    };
}
