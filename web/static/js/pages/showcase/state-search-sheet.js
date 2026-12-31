/**
 * state-search-sheet.js — Showcase ESM（230-T1／T2）
 *
 * 手機搜尋列展開時同步聚焦當前牆搜尋框；Enter 收起與收起收尾（CD-5、CD-6）；條件列與改字（CD-9、CD-10）。mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */
export function stateSearchSheet() {
    return {
        // 必須同步：iPhone 只在手指那一下裡叫得出鍵盤（CD-3）
        openSearchSheet() {
            if (this.msActive) return; // 233b-T5 多選中忽略開搜尋列事件
            const el = this.showFavoriteActresses ? this.$refs.actressSearchInput : this.$refs.videoSearchInput;
            if (!el) return;
            el.focus({ preventScroll: true });
            if (el.value) el.select();
        },

        // 手機按 Enter 只負責收起；套用交給 onSearchSheetClosed（CD-6）
        onSearchSheetEnter(event) {
            if (event.isComposing || event.keyCode === 229) return;
            if (this._pillPopoverEnabled) return;
            Alpine.store('ui').toolbarOpen = false;
        },

        // 條件列顯示條件（CD-9）：有條件、且當下這面牆不在載入中或讀取失敗
        _showConditionBar() {
            if (this._heroCardReconcilePending) return false;
            if (this.showFavoriteActresses ? (this.actressLoading || this.actressError) : (this.loading || this.error)) return false;
            return this._hasActiveFilterForCurrentTab();
        },

        // 條件列出現／長高時 scroll anchoring 會推 scrollY，丟掉收合基準才不會誤收搜尋列（CD-7）
        syncConditionBar() {
            void [this._showConditionBar(), this.pills.length, this.actressPills.length, this.search, this.actressSearch];
            this._rebaseScrollCollapse?.();
        },

        // 拿掉打的字那一枚：清空當下這面牆的框，再走既有的套用入口
        removeSearchCondition() {
            if (this.showFavoriteActresses) {
                this.actressSearch = '';
                this.onActressSearchChange();
                return;
            }
            this.search = '';
            this.onSearchChange();
        },

        // 點條件列上打的字（CD-10）
        editSearchCondition() {
            Alpine.store('ui').toolbarOpen = true;
            this.openSearchSheet();
        },

        // 點條件列上的 keyword：它和框裡的字互搬，結果集不變，所以不重篩（CD-10）
        editKeywordCondition(value) {
            const norm = this.normalizePillValue(value);
            const next = this.pills.filter((p) => !(p.dim === 'keyword' && this.normalizePillValue(p.value) === norm));
            const other = this.search.trim();
            if (other !== '') {
                const otherNorm = this.normalizePillValue(other);
                if (otherNorm !== norm && !next.some((p) => p.dim === 'keyword' && this.normalizePillValue(p.value) === otherNorm)) {
                    next.push({ dim: 'keyword', value: other });
                }
            }
            this.pills = next;
            this.search = value;
            this._appliedSearch = value;
            this.saveState();
            this.editSearchCondition();
            this.$nextTick(() => this.$refs.videoSearchInput?.select());
        },

        // 把當下這面牆還沒套用的字套掉（載入中為 null 不套）
        _applyPendingSearch() {
            if (this.showFavoriteActresses) {
                if (this._appliedActressSearch !== null && this.actressSearch !== this._appliedActressSearch) this.onActressSearchChange();
                return;
            }
            if (this._appliedSearch !== null && this.search !== this._appliedSearch) this.onSearchChange();
        },

        // 搜尋列收起的唯一收尾點（CD-5），只在手機做
        onSearchSheetClosed() {
            if (this._pillPopoverEnabled !== false) return;
            const active = globalThis.document?.activeElement;
            if (active?.closest?.('.showcase-toolbar')) active.blur();
            this._applyPendingSearch();
            if (this.showFavoriteActresses) return;
            if (this.search.trim() !== '' && this.search === this._appliedSearch && this.filteredCount > 0) this.recentRecord?.(this.search);
        },
    };
}
