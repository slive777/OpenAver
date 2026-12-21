/**
 * part-label.js — 分集標記顯示字串（TASK-122-T3，CD-122-5）
 *
 * 只消費後端已定案的 `part_tokens` 陣列做格式化，不得在此重新判斷分組、
 * 不得剝 token、不得自己算 part number（spec §4.1／CD-122-5）。
 */

const PART_TAIL_RE = /^(.*?)([0-9]+|[A-Z])$/;

export function formatPartLabel(tokens) {
    if (!tokens || tokens.length < 2) return '';
    const parsed = tokens.map(tok => PART_TAIL_RE.exec(tok));
    if (parsed.some(m => !m)) return window.t('showcase.video.part_count_fallback', { n: tokens.length });
    const prefixes = parsed.map(m => m[1]);
    const isLetter = parsed.map(m => /^[A-Z]$/.test(m[2]));
    const samePrefix = prefixes.every(p => p === prefixes[0]);
    const sameKind = isLetter.every(k => k === isLetter[0]);
    if (!samePrefix || !sameKind) return window.t('showcase.video.part_count_fallback', { n: tokens.length });
    if (tokens.length === 2) return tokens.join('/');
    const last = isLetter[0] ? parsed[parsed.length - 1][2] : tokens[tokens.length - 1];
    return `${tokens[0]}–${last}`;  // en dash
}
