/**
 * state-wall-job.js — 影片牆長跑殼與劇照批次分片（TASK-233b-T7）
 *
 * mergeState 分片，不帶 init()（FE-ALPINE-05）。
 * 批次下載劇照不帶登入查詢參數（BE-SCRAPER-19）。
 */

import { classifySampleFetch, stillsTargets, stillsSummary } from '@/showcase/wall-logic.js';

export function stateWallJob() {
    return {
        wallJob: null,
        _wallJobSpec: null,
        _wallJobStop: false,
        _wallJobAutoStopped: false,
        _wallStillsGot: {},
        _wallQuietRuns: 0,

        async wallQuietRun(fn) {
            this._wallQuietRuns += 1;
            try {
                return await fn();
            } finally {
                this._wallQuietRuns -= 1;
            }
        },

        wallJobStart({ labelKey, confirmKey = null, total, run, finish }) {
            if (this.wallJob || total <= 0) return false;
            globalThis.Alpine?.store?.('toast')?.hide?.();
            this._wallJobStop = false;
            this._wallJobSpec = { run, finish };
            if (confirmKey && total > 100) {
                this.wallJob = { phase: 'confirm', labelKey, confirmKey, total, done: 0 };
                return true;
            }
            this.wallJob = { phase: 'running', labelKey, confirmKey, total, done: 0 };
            return this._wallJobRun();
        },

        wallJobConfirm() {
            if (this.wallJob?.phase !== 'confirm') return false;
            this.wallJob.phase = 'running';
            return this._wallJobRun();
        },

        async _wallJobRun() {
            const spec = this._wallJobSpec;
            const total = this.wallJob.total;
            try {
                await spec.run({
                    shouldStop: () => this._wallJobStop,
                    tick: (n = 1) => {
                        if (this.wallJob) this.wallJob.done += n;
                    },
                });
            } catch (err) {
                console.error('wall job failed:', err);
            }
            const result = {
                stopped: this._wallJobStop,
                done: this.wallJob?.done || 0,
                total,
            };
            this.wallJob = null;
            this._wallJobSpec = null;
            if (spec?.finish) {
                await spec.finish(result);
            }
            return result;
        },

        wallJobCancel() {
            if (this.wallJob?.phase !== 'confirm') return;
            this.wallJob = null;
            this._wallJobSpec = null;
        },

        wallJobStop() {
            if (this.wallJob?.phase !== 'running') return;
            this._wallJobStop = true;
            this.wallJob.phase = 'stopping';
        },

        wallJobAbort() {
            try {
                this.wallJobStop();
            } catch (err) {
                console.error('wall job abort failed:', err);
            }
        },

        wallJobLocked() {
            return !!this.wallJob;
        },

        wallJobReset() {
            this._wallJobAutoStopped = false;
            this._wallStillsGot = {};
        },

        wallJobBeforeLeave() {
            if ((!this.wallJob || this.wallJob.phase === 'confirm') && this._wallQuietRuns === 0) return true;
            // eslint-disable-next-line no-alert -- batch job page-leave confirm, same pattern as search/scanner
            const ok = confirm(window.t('scanner.leave_warning.confirm', {
                message: window.t('showcase.wall.job_leave_warning'),
            }));
            if (!ok) return false;
            this.wallJobAbort();
            return true;
        },

        wallJobUnloadMessage() {
            if ((this.wallJob && this.wallJob.phase !== 'confirm') || this._wallQuietRuns > 0) {
                return window.t('showcase.wall.job_leave_warning');
            }
            return null;
        },

        wallStillsBatch() {
            const targets = stillsTargets(this.wallSelectedWorks?.() || [], this._wallStillsGot);
            if (!targets.length) {
                this.showToast?.(window.t('showcase.wall.stills_no_target'), 'info');
                return false;
            }
            const tally = { ok: 0, not_found: 0, unreachable: 0, multi: 0, failed: 0 };
            let end = null;
            return this.wallJobStart({
                labelKey: 'showcase.samples.fetch_btn',
                confirmKey: 'showcase.wall.job_confirm_samples',
                total: targets.length,
                run: async ({ shouldStop, tick }) => {
                    let streak = 0;
                    for (let i = 0; i < targets.length; i++) {
                        if (shouldStop()) break; // 233b-T7 停止後不再送
                        const work = targets[i];
                        const res = await this._wallStillsOne(work);
                        if (res.kind === 'closing') {
                            end = 'closing';
                            break;
                        }
                        if (Object.prototype.hasOwnProperty.call(tally, res.kind)) {
                            tally[res.kind] += 1;
                        }
                        tick();
                        if (res.kind === 'ok') {
                            this._wallStillsGot[work.path] = true;
                        }
                        if (res.streak === 'inc') streak += 1;
                        else if (res.streak === 'reset') streak = 0;
                        if (streak >= 3 && !this._wallJobAutoStopped && !shouldStop() && i < targets.length - 1) { // 233b-T7 連三自動停
                            this._wallJobAutoStopped = true;
                            end = 'halt';
                            break;
                        }
                    }
                },
                finish: ({ stopped }) => {
                    const finalEnd = end || (stopped ? 'stopped' : null);
                    const { headKey, parts, type } = stillsSummary(tally, finalEnd);
                    const head = headKey ? window.t(headKey) : '';
                    const body = parts
                        .map(([key, count]) => window.t(key, { count }))
                        .join(window.t('showcase.wall.job_summary_sep'));
                    const msg = [head, body].filter(Boolean).join('\n');
                    if (msg) this.showToast?.(msg, type, 8000);
                },
            });
        },

        async _wallStillsOne(work) {
            let status = 0;
            let data = null;
            try {
                const resp = await fetch('/api/scraper/fetch-samples', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ file_path: work.path, number: work.number }),
                });
                status = resp.status;
                data = await resp.json();
            } catch (err) {
                console.error('batch fetch samples failed:', err);
                data = null;
            }
            let hasStills = false;
            if (data?.success) {
                const fresh = await this.refreshVideoData?.(work);
                const versions = Array.isArray(fresh?.versions) ? fresh.versions : [];
                const target = (fresh && fresh.path === work.path)
                    ? fresh
                    : (versions.find((v) => v.path === work.path) || fresh || work);
                hasStills = (target?.sample_images || []).length > 0;
            }
            return classifySampleFetch({ status, data, hasStills });
        },
    };
}
