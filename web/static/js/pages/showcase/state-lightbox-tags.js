/**
 * state-lightbox-tags.js — Showcase ESM（149a-T2）
 *
 * 燈箱自訂標籤（User Tags）：加一個標籤、刪掉它，唯讀來源的片走既有 toast。
 * 從 state-lightbox.js 拆出，逐字搬移，見 plan-149a.md CD-149a-1／CD-149a-2。
 */

import { _recomputeVideoBadges, _hiddenTagKeys } from '@/showcase/state-base.js';
import { visibleUserTags, lightboxWorkTags, isTagHidden } from '@/shared/tag-display.js';
import { versionsOf, writeWorkFields } from './work-versions.js';

export function stateLightboxTags() {
    return {
        // User Tags 狀態
        addingLbTag: false,
        newLbTagValue: '',
        _lbTagRemoveUntil: {},

        // 199a-T7 第 5 列：作品標籤／你的標籤清單
        lbxWorkTags() { return lightboxWorkTags(this.currentLightboxVideo, _hiddenTagKeys); },
        lbxUserTags() { return visibleUserTags(this.currentLightboxVideo, _hiddenTagKeys); },
        _lbTagFocusPlus() { this.$nextTick?.(() => this.$refs?.lbTagPlus?.focus?.()); },

        // 展開 inline 輸入框並 focus
        showAddLbTagInput() {
            if (this._navBlockedByFocalEdit?.()) return;
            this.addingLbTag = true;
            this.newLbTagValue = '';
            this.$nextTick(() => this.$refs.lbTagInput?.focus());
        },

        // 確認新增 tag — 呼叫 POST /api/user-tags
        async confirmAddLbTag() {
            const video = this.currentLightboxVideo;
            const tag = (this.newLbTagValue || '').trim();
            if (!tag) {
                this.addingLbTag = false;
                return;
            }
            if (!video?.path) {
                this.addingLbTag = false;
                return;
            }
            if (isTagHidden(tag, _hiddenTagKeys)) {
                this.showToast(window.t('showcase.lightbox.tag_blacklisted'), 'info');
                this.addingLbTag = false;
                this.newLbTagValue = '';
                return;
            }
            const existingTags = video.user_tags || [];
            if (existingTags.includes(tag)) {
                // 重複 tag，靜默忽略
                this.addingLbTag = false;
                this.newLbTagValue = '';
                return;
            }
            await this._applyUserTagsChange({ add: [tag] });
            this.addingLbTag = false;
            this.newLbTagValue = '';
        },

        // 取消輸入框
        cancelAddLbTag() {
            this.addingLbTag = false;
            this.newLbTagValue = '';
            this._lbTagFocusPlus();
        },

        _lbTagDraftPending() {
            return !!(this.addingLbTag && (this.newLbTagValue || '').trim());
        },

        lbAdvEditDimmerClick() {
            if (this.lbxPressedInBox?.()) return;
            if (this._advEditCell) return;
            this.closeAdvEdit();
        },

        lbActressEditDimmerClick() {
            if (this.lbxPressedInBox?.()) return;
            if (this._actressEditCell || this.actressAliasInputOpen || this.actressAliasRemove || this.actressPrimaryPickOpen || this.actressMergeView) return;
            this.dismissActressEdit();
        },

        // 刪除 user tag — 呼叫 POST /api/user-tags {remove: [tag]}
        async removeLbUserTag(tag) {
            const path = this.currentLightboxVideo?.path;
            if (!path) return;
            if (Date.now() < (this._lbTagRemoveUntil[path] || 0)) return;
            this._lbTagRemoveUntil[path] = Infinity;
            const ok = await this._applyUserTagsChange({ remove: [tag] });
            this._lbTagRemoveUntil[path] = ok ? Date.now() + 500 : 0;
        },

        async _applyUserTagsChange({ add = [], remove = [] }) {
            const video = this.currentLightboxVideo;
            const dicts = versionsOf(video).slice();
            if (!video?.path) return false;
            try {
                const resp = await fetch('/api/user-tags', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        file_path: video.path,
                        ...(add.length ? { add } : {}),
                        ...(remove.length ? { remove } : {}),
                    }),
                });
                if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
                const data = await resp.json();
                if (data.success) {
                    const list = Array.isArray(data.work_user_tags) ? data.work_user_tags : data.user_tags;
                    writeWorkFields(dicts, { user_tags: list }, this.paginatedVideos, this.currentLightboxVideo).forEach((d) => _recomputeVideoBadges(d));
                    if (data.readonly_no_output) {
                        this.showToast(window.t('showcase.lightbox.tag_nfo_not_written'), 'info');
                    }
                    if (data.nfo_write_blocked) {
                        this.showToast(window.t('showcase.lightbox.tag_nfo_write_blocked'), 'info');
                    }
                    return true;
                } else {
                    throw new Error(data.error || 'API failed');
                }
            } catch (e) {
                this.showToast(window.t('showcase.lightbox.tag_api_failed'), 'error');
                return false;
            }
        },
    };
}
