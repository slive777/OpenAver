/**
 * state-recent-search.js — 最近搜尋 Alpine 分片工廠（TASK-221b-T1）
 * 分片工廠：無啟動鉤子、無欄位監聽、顯示判斷用 recentShown() 方法。
 *
 * 注入簽名（主 session 定死，T2／T3 照此接線）：
 *   getText(this) → string
 *   pick(this, word)
 *   isBlocked(this) → boolean；沒給＝永遠 false
 *   foundCount(this) → number；沒給＝不啟用影片牆打字記錄
 * 儲存：每次存取取 globalThis.sessionStorage（或工廠選填 storage）；try/catch 全吞。
 * 計時器：呼叫時才取全域 setTimeout／clearTimeout。
 */

import { readList, pushWord, typingStep, STORAGE_KEY } from './recent-search.js';

/**
 * @param {{
 *   getText: (ctx: object) => string,
 *   pick: (ctx: object, word: string) => void,
 *   isBlocked?: (ctx: object) => boolean,
 *   foundCount?: (ctx: object) => number,
 *   storage?: { getItem: Function, setItem: Function, removeItem?: Function },
 * }} deps
 */
export function recentSearchState(deps = {}) {
    const getTextFn = deps.getText || (() => '');
    const pickFn = deps.pick || (() => {});
    const isBlockedFn = deps.isBlocked;
    const foundCountFn = deps.foundCount;
    const storageOpt = deps.storage;
    const typingEnabled = typeof foundCountFn === 'function';

    function storageOf() {
        return storageOpt ?? globalThis.sessionStorage;
    }

    function textOf(ctx) {
        const raw = getTextFn(ctx);
        return typeof raw === 'string' ? raw : '';
    }

    function blockedOf(ctx) {
        if (typeof isBlockedFn !== 'function') return false;
        return !!isBlockedFn(ctx);
    }

    return {
        recentOpen: false,
        recentItems: [],
        _recentCand: null,
        _recentCandProvisional: false,
        _recentTimerId: null,
        _recentSettleText: null,
        _recentComposing: false,

        _recentStorage() {
            return storageOf();
        },

        _recentFound() {
            if (!typingEnabled) return false;
            return Number(foundCountFn(this)) > 0;
        },

        _recentClearTimer() {
            if (this._recentTimerId != null) {
                clearTimeout(this._recentTimerId);
                this._recentTimerId = null;
            }
            this._recentSettleText = null;
        },

        _recentWrite(list) {
            try {
                storageOf().setItem(STORAGE_KEY, JSON.stringify(list));
            } catch {
                /* 隱私模式／配額：吞掉 */
            }
            this.recentItems = list;
        },

        _recentCommit(word) {
            if (word == null || word === '') return;
            let list = [];
            try {
                list = readList(storageOf());
            } catch {
                list = [];
            }
            const next = pushWord(list, word);
            this._recentWrite(next);
        },

        _recentOpenList() {
            let items = [];
            try {
                items = readList(storageOf());
            } catch {
                items = [];
            }
            this.recentItems = items;
            this.recentOpen = true;
        },

        _recentApplyStep(result) {
            this._recentCand = result.cand;
            if (result.cand == null) this._recentCandProvisional = false;
            if (result.submit) this._recentCommit(result.submit);
        },

        _recentArmTimer(settleText) {
            this._recentClearTimer();
            if (!typingEnabled) return;
            if (settleText === '') return;
            this._recentSettleText = settleText;
            const self = this;
            this._recentTimerId = setTimeout(() => {
                self._recentTimerId = null;
                self._recentOnSettle();
            }, 1000);
        },

        _recentOnSettle() {
            if (!typingEnabled) return;
            const now = textOf(this).trim();
            const settleText = this._recentSettleText;
            this._recentSettleText = null;
            const found = this._recentFound();
            const result = typingStep(this._recentCand, {
                type: 'settle',
                now,
                settleText: settleText == null ? '' : settleText,
                found,
            });
            this._recentApplyStep(result);
            if (this._recentCand != null) {
                this._recentCandProvisional = this._recentComposing;
            }
        },

        _recentOnUserInput(event) {
            const eventValue = event?.target?.value;
            const v = (typeof eventValue === 'string' ? eventValue : textOf(this)).trim();
            if (v === '') {
                this._recentOpenList();
            } else {
                this.recentOpen = false;
            }

            if (!typingEnabled) return;

            let result = typingStep(this._recentCand, { type: 'input', v });
            if ((this._recentComposing || event?.isComposing) && this._recentCandProvisional && result.submit && v !== '') {
                result = { cand: null, submit: null };
            }
            this._recentApplyStep(result);
            this._recentArmTimer(v);
        },

        _recentLeave() {
            this._recentClearTimer();
            this._recentCandProvisional = false;
            if (typingEnabled) {
                const result = typingStep(this._recentCand, { type: 'leave' });
                this._recentApplyStep(result);
            }
        },

        recentShown() {
            return (
                !!this.recentOpen &&
                Array.isArray(this.recentItems) &&
                this.recentItems.length > 0 &&
                textOf(this).trim() === '' &&
                !blockedOf(this)
            );
        },

        recentClose() {
            this.recentOpen = false;
        },

        recentRecord(text) {
            try {
                this._recentCommit(text);
            } catch {
                /* 不得 throw */
            }
        },

        recentPick(word) {
            try {
                this.recentRecord(word);
            } catch {
                /* 儲存壞掉不得擋搜尋 */
            }
            pickFn(this, word);
            this._recentClearTimer();
            this._recentCand = null;
            this._recentCandProvisional = false;
            this.recentClose();
            if (typeof document !== 'undefined' && document.activeElement?.blur) {
                document.activeElement.blur();
            }
        },

        recentClear() {
            try {
                this._recentWrite([]);
            } catch {
                this.recentItems = [];
            }
            this._recentClearTimer();
            this._recentCand = null;
            this._recentCandProvisional = false;
            this.recentClose();
        },

        recentOutsidePointerdown(event) {
            const t = event?.target;
            if (typeof t?.closest === 'function') {
                if (t.closest('[data-recent-input],[data-recent-list]')) return;
            }
            this.recentClose();
        },

        recentWheel() {
            this.recentClose();
        },

        recentInput: {
            '@focus'() {
                this._recentOpenList();
            },
            '@pointerdown'() {
                this._recentOpenList();
            },
            '@input'(event) {
                this._recentOnUserInput(event);
            },
            '@keydown.escape'() {
                this.recentClose();
            },
            '@compositionstart'() {
                this._recentComposing = true;
            },
            '@compositionend'(event) {
                this._recentComposing = false;
                this._recentCandProvisional = false;
                this._recentOnUserInput({ target: event?.target, isComposing: false });
            },
            '@focusout'(event) {
                const related = event?.relatedTarget;
                if (typeof related?.closest === 'function' && related.closest('[data-recent-list]')) {
                    return;
                }
                if (globalThis.document?.hasFocus?.() === false) return;
                this._recentLeave();
                this.recentClose();
            },
        },
    };
}
