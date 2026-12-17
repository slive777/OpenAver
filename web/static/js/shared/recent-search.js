/**
 * recent-search.js — 最近搜尋純函式（TASK-221b-T1）
 * 純函式模組：不碰瀏覽器全域物件。
 */

const STORAGE_KEY = 'openaver_recent_searches';
const MAX_ITEMS = 5;
const MAX_LEN = 100;

function dedupeKey(text) {
    return text.normalize('NFKC').toLowerCase();
}

/**
 * 讀 sessionStorage；任何例外或非「字串陣列」→ 空清單。
 * 每筆 trim 後非空且 ≤100 字，>5 截斷。
 */
export function readList(storage) {
    try {
        const raw = storage.getItem(STORAGE_KEY);
        if (raw == null || raw === '') return [];
        const parsed = JSON.parse(raw);
        if (!Array.isArray(parsed) || !parsed.every((x) => typeof x === 'string')) {
            return [];
        }
        const out = [];
        for (const s of parsed) {
            const t = s.trim();
            if (t !== '' && t.length <= MAX_LEN) out.push(t);
            if (out.length >= MAX_ITEMS) break;
        }
        return out;
    } catch {
        return [];
    }
}

/**
 * 推入一詞：去重鍵 NFKC+lower；同鍵移到最前並保留最新拼法；≤5；>100 不記。
 * @param {string[]} list
 * @param {string} text
 * @returns {string[]}
 */
export function pushWord(list, text) {
    const base = Array.isArray(list) ? list : [];
    const t = typeof text === 'string' ? text.trim() : '';
    if (t === '' || t.length > MAX_LEN) {
        return base.slice(0, MAX_ITEMS);
    }
    const key = dedupeKey(t);
    const next = [t];
    for (const item of base) {
        if (dedupeKey(item) !== key) next.push(item);
    }
    return next.slice(0, 5);
}

/**
 * 打字狀態機一步（CD-221b-4）。
 * @param {string|null} cand
 * @param {{ type: 'input', v: string } | { type: 'settle', now: string, settleText: string, found: boolean } | { type: 'leave' }} event
 * @returns {{ cand: string|null, submit: string|null }}
 */
export function typingStep(cand, event) {
    if (event.type === 'input') {
        const v = event.v;
        if (v === '') {
            return { cand: null, submit: cand };
        }
        if (cand !== null && !v.startsWith(cand) && !cand.startsWith(v)) {
            return { cand: null, submit: cand };
        }
        if (cand !== null && v.startsWith(cand) && v.length > cand.length) {
            return { cand: null, submit: null };
        }
        return { cand, submit: null };
    }

    if (event.type === 'settle') {
        const { now, settleText, found } = event;
        if (now === '' || now !== settleText) {
            return { cand, submit: null };
        }
        if (!found) {
            return { cand: null, submit: null };
        }
        if (cand !== null && cand.length > now.length && cand.startsWith(now)) {
            return { cand, submit: null };
        }
        return { cand: now, submit: null };
    }

    if (event.type === 'leave') {
        return { cand: null, submit: cand };
    }

    return { cand, submit: null };
}

export { STORAGE_KEY, MAX_ITEMS, MAX_LEN };
