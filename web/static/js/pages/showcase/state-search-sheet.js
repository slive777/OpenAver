/**
 * state-search-sheet.js — Showcase ESM（230-T1）
 *
 * 手機搜尋列展開時同步聚焦當前牆搜尋框。mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */
export function stateSearchSheet() {
    return {
        // 必須同步：iPhone 只在手指那一下裡叫得出鍵盤（CD-3）
        openSearchSheet() {
            const el = this.showFavoriteActresses ? this.$refs.actressSearchInput : this.$refs.videoSearchInput;
            if (!el) return;
            el.focus({ preventScroll: true });
            if (el.value) el.select();
        },
    };
}
