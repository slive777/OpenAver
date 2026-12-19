// TASK-224b-T8：作品／相似片正規化、星階級、女優標籤（純邏輯）。

import { PICK_TIERS, pickTierRank } from '../pick-tier.js';

export const STILLS_MAX = 18;
export const SIMILAR_MAX = 12;

const TIER_BY_RATING = [null, ...PICK_TIERS];

export function starTier(userRating) {
    return TIER_BY_RATING[pickTierRank(userRating)];
}

export function actressLabel(actresses, more = (n) => `+${n}`) {
    if (!Array.isArray(actresses)) return '';
    const names = [];
    for (const a of actresses) {
        if (typeof a !== 'string') continue;
        const t = a.trim();
        if (t) names.push(t);
    }
    if (names.length === 0) return '';
    if (names.length === 1) return names[0];
    return names[0] + more(names.length - 1);
}

export function cardLabelLines(item, more) {
    const number = item && typeof item.number === 'string' ? item.number : '';
    const actress = actressLabel(item && item.actresses, more);
    const lines = [];
    if (actress) lines.push(actress);
    if (number) lines.push(number);
    return lines;
}

function truncateToWidth(text, widthPx, fontPx, measure) {
    if (measure(text, fontPx) <= widthPx) return text;
    const ell = '…';
    let s = text;
    while (s.length > 0 && measure(s + ell, fontPx) > widthPx) s = s.slice(0, -1);
    return s.length ? s + ell : ell;
}

export function fitLabel(lines, widthPx, measure, { maxPx = 26, minPx = 22 } = {}) {
    let fontPx = maxPx;
    while (fontPx > minPx) {
        if (lines.every((line) => measure(line, fontPx) <= widthPx)) {
            return { fontPx, lines: [...lines] };
        }
        fontPx -= 1;
    }
    return {
        fontPx: minPx,
        lines: lines.map((line) => truncateToWidth(line, widthPx, minPx, measure)),
    };
}

function positiveInt(v) {
    const n = Math.trunc(Number(v));
    return Number.isFinite(n) && n > 0 ? n : null;
}

export function normalizeParts(raw) {
    if (!raw || typeof raw !== 'object') {
        return { parts: [], index: 0, videoId: null, userRating: 0, stills: [] };
    }
    const parts = Array.isArray(raw.parts)
        ? raw.parts.filter((p) => p && typeof p.url === 'string')
        : [];
    let index = Math.trunc(Number(raw.index));
    if (!Number.isFinite(index) || index < 0 || index >= parts.length) index = 0;
    const stills = [];
    if (Array.isArray(raw.stills)) {
        for (const s of raw.stills) {
            if (typeof s === 'string' && s) {
                stills.push(s);
                if (stills.length >= STILLS_MAX) break;
            }
        }
    }
    return {
        parts,
        index,
        videoId: positiveInt(raw.video_id),
        userRating: pickTierRank(raw.user_rating),
        stills,
    };
}

function strField(v) {
    return typeof v === 'string' ? v : '';
}

export function normalizeSimilar(raw) {
    if (!raw || typeof raw !== 'object' || !Array.isArray(raw.results)) {
        return { items: [] };
    }
    const items = [];
    for (const row of raw.results) {
        if (!row || typeof row !== 'object') continue;
        const videoId = positiveInt(row.video_id);
        const path = typeof row.path === 'string' ? row.path : '';
        if (!videoId || !path) continue;
        const actresses = Array.isArray(row.actresses)
            ? row.actresses.filter((a) => typeof a === 'string')
            : [];
        items.push({
            videoId,
            path,
            number: strField(row.number),
            title: strField(row.title),
            coverUrl: strField(row.cover_url),
            coverFullUrl: strField(row.cover_full_url),
            actresses,
            userRating: pickTierRank(row.user_rating),
            isVr: row.is_vr === true,
            focal: {
                auto_focal: strField(row.auto_focal),
                crop_mode: strField(row.crop_mode),
            },
        });
        if (items.length >= SIMILAR_MAX) break;
    }
    return { items };
}
