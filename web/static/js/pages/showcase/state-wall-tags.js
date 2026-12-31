/**
 * state-wall-tags.js — 影片牆批次標籤狀態與事件分片（TASK-233b-T9）
 *
 * mergeState 分片，不帶 init()（FE-ALPINE-05）。
 */

import { _allVideos, _hiddenTagKeys, _recomputeVideoBadges } from '@/showcase/state-base.js';
import { isTagHidden } from '@/shared/tag-display.js';
import { versionsOf, writeWorkFields } from '@/showcase/work-versions.js';
import { tagUniverse, tagChips, planTag } from '@/showcase/wall-logic.js';

const TAG_BATCH_TOAST_MS = 8000;

function showTagBatchToast(ctx, res, { tag, mode, op, stopped = false, undo = false, remaining = [] }) {
    const okCount = res?.ok?.length || 0;
    const failCount = res?.failed || 0;
    const nfoCount = res?.nfo || 0;
    if (okCount === 0 && failCount === 0 && nfoCount === 0) return;

    if (undo && okCount > 0 && failCount === 0 && nfoCount === 0 && !stopped) {
        ctx.showToast?.(window.t('showcase.wall.undone'), 'success');
        return;
    }

    const head = stopped ? window.t('showcase.wall.job_stopped') : '';
    const parts = [];
    if (okCount > 0) {
        const okKey = undo
            ? 'showcase.wall.undone_count'
            : (mode === 'add' ? 'showcase.wall.tag_added_count' : 'showcase.wall.tag_removed_count');
        parts.push(window.t(okKey, undo ? { count: okCount } : { count: okCount, tag }));
    }
    if (failCount > 0) {
        parts.push(window.t('showcase.wall.pick_failed_count', { count: failCount }));
    }
    if (nfoCount > 0) {
        parts.push(window.t('showcase.wall.tag_nfo_count', { count: nfoCount }));
    }

    const msg = [head, parts.join(window.t('showcase.wall.job_summary_sep'))].filter(Boolean).join('\n');
    const type = (failCount > 0 && okCount === 0)
        ? 'error'
        : ((failCount > 0 || stopped || nfoCount > 0) ? 'warning' : 'success');

    const nextOp = undo ? op : (mode === 'add' ? 'remove' : 'add');
    const undoList = undo
        ? ((stopped || failCount > 0) && remaining.length > 0 ? remaining : [])
        : (okCount > 0 ? res.ok : []);
    const action = undoList.length > 0
        ? {
            label: window.t('showcase.wall.undo'),
            onClick: () => ctx.wallTagsUndo(tag, nextOp, undoList),
        }
        : undefined;

    if (action) {
        ctx.showToast?.(msg, type, TAG_BATCH_TOAST_MS, action);
    } else {
        ctx.showToast?.(msg, type, TAG_BATCH_TOAST_MS);
    }
}

export function stateWallTags() {
    return {
        wallTags: null,
        wallTagDraft: '',

        wallTagsOpen() {
            if (!this.msActive || this.msCount === 0 || this.wallJob) return;
            this.wallTagDraft = '';
            const order = tagUniverse(_allVideos, (t) => isTagHidden(t, _hiddenTagKeys));
            this.wallTags = {
                items: tagChips(order, this.wallSelectedWorks()),
                pending: '',
            };
        },

        wallTagsClose() {
            this.wallTags = null;
            this.wallTagDraft = '';
        },

        wallTagsToggle() {
            if (this.wallTags) this.wallTagsClose();
            else this.wallTagsOpen();
        },

        wallTagsRecount() {
            if (!this.wallTags) return;
            const order = this.wallTags.items.map((i) => i.tag);
            this.wallTags.items = tagChips(order, this.wallSelectedWorks());
        },

        wallTagsApply(tag) {
            if (this.wallJob || this.msCount === 0) return;
            return this._wallTagsRun(tag, planTag(this.wallSelectedWorks(), tag));
        },

        wallTagsSubmit(e) {
            if (e?.isComposing || e?.keyCode === 229) return;
            const tag = (this.wallTagDraft || '').trim();
            if (!tag || this.wallJob) return;
            if (isTagHidden(tag, _hiddenTagKeys)) {
                this.showToast?.(window.t('showcase.lightbox.tag_blacklisted'), 'info');
                this.wallTagDraft = '';
                return;
            }
            const plan = planTag(this.wallSelectedWorks(), tag);
            this.wallTagDraft = '';
            if (plan.mode === 'remove') return; // 233b-T9 打的字全部都有＝忽略
            return this._wallTagsRun(tag, plan);
        },

        _wallTagsRun(tag, { mode, items }) {
            const paths = items.map((w) => w.path);
            if (this.wallTags) this.wallTags.pending = tag;
            let res = { ok: [], failed: 0, nfo: 0 };
            const labelKey = mode === 'add' ? 'showcase.wall.tag_job_add' : 'showcase.wall.tag_job_remove';
            const confirmKey = mode === 'add' ? 'showcase.wall.job_confirm_tag_add' : 'showcase.wall.job_confirm_tag_remove';
            return this.wallJobStart({
                labelKey,
                confirmKey,
                total: paths.length,
                run: async ({ shouldStop, tick }) => {
                    res = await this._wallTagsSend(paths, tag, mode, { shouldStop, onProgress: tick });
                },
                finish: ({ stopped }) => {
                    if (this.wallTags) {
                        this.wallTags.pending = '';
                        if (mode === 'add' && res.ok.length > 0 && !this.wallTags.items.some((i) => i.tag === tag)) {
                            this.wallTags.items.unshift({ tag, have: 0, state: 'none' });
                        }
                        this.wallTagsRecount();
                    }
                    showTagBatchToast(this, res, { tag, mode, stopped });
                },
            });
        },

        async _wallTagsSend(paths, tag, op, { shouldStop, onProgress } = {}) {
            const ok = [];
            let failed = 0;
            let nfo = 0;
            for (const path of paths || []) {
                if (shouldStop?.()) break; // 233b-T9 停止後不再送
                try {
                    const resp = await fetch('/api/user-tags', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ file_path: path, [op]: [tag] }),
                    });
                    let data = null;
                    if (resp.ok) {
                        data = await resp.json();
                    }
                    if (resp.ok && data?.success) {
                        ok.push(path);
                        if (data.nfo_write_blocked || data.readonly_no_output) nfo += 1;
                        const list = Array.isArray(data.work_user_tags) ? data.work_user_tags : data.user_tags;
                        this._wallTagsWrite(path, list);
                    } else {
                        failed += 1;
                    }
                } catch (err) {
                    console.error('batch user tags failed:', err);
                    failed += 1;
                }
                onProgress?.();
            }
            return { ok, failed, nfo };
        },

        _wallTagsWrite(path, list) {
            const work = _allVideos.find((w) => versionsOf(w).some((v) => v.path === path));
            if (!work) return;
            writeWorkFields(
                versionsOf(work).slice(),
                { user_tags: list },
                this.paginatedVideos,
                this.currentLightboxVideo,
            ).forEach((d) => _recomputeVideoBadges(d));
        },

        wallTagsUndo(tag, op, paths) {
            const list = Array.isArray(paths) ? paths : [];
            if (list.length === 0) return false;
            const remainingFrom = (res) => {
                const donePaths = new Set(res?.ok || []);
                return list.filter((p) => !donePaths.has(p));
            };
            if (this.msActive) {
                let res = { ok: [], failed: 0, nfo: 0 };
                return this.wallJobStart({
                    labelKey: 'showcase.wall.undo',
                    total: list.length,
                    run: async ({ shouldStop, tick }) => {
                        res = await this._wallTagsSend(list, tag, op, { shouldStop, onProgress: tick });
                    },
                    finish: ({ stopped }) => {
                        if (this.wallTags) {
                            this.wallTags.pending = '';
                            this.wallTagsRecount();
                        }
                        showTagBatchToast(this, res, {
                            tag,
                            op,
                            stopped,
                            undo: true,
                            remaining: remainingFrom(res),
                        });
                    },
                });
            }
            return (async () => {
                const run = () => this._wallTagsSend(list, tag, op);
                const res = await (this.wallQuietRun ? this.wallQuietRun(run) : run());
                showTagBatchToast(this, res, {
                    tag,
                    op,
                    stopped: false,
                    undo: true,
                    remaining: remainingFrom(res),
                });
                if (!this.lightboxOpen && !this._pickHasInFlight?.() && this._wallSetStale?.()) this.applyFilterAndSort?.();
                return res;
            })();
        },

        wallTagsClickCapture(e) {
            if (!this.wallTags || this.wallJob) return; // 確認中或跑著期間點任何地方都不收小窗
            if (e?.target?.closest?.('.ms-tags, .wall-menu, .fluent-toast, [data-ms="tags"]')) return;
            this.wallTagsClose();
            if (e?.target?.closest?.('[data-wall-path], .hero-card')) {
                e?.preventDefault?.();
                e?.stopPropagation?.();
            }
        },
    };
}
