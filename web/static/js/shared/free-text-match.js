/**
 * free-text-match.js — 自由文字模糊比對唯一實作（TASK-221c-T1，CD-221c-2）
 *
 * 從 state-videos.js `_computeFilteredVideos` 的 searchMatch 段逐字搬移。
 * 空白／falsy 回 null；不得 import pill-filter.js（避免循環）。
 */

export function buildFreeTextMatcher(text, nameToGroup, tagToGroup) {
    if (!text || !String(text).trim()) return null;
    // 分割多個關鍵字（用空格分隔，過濾空字串）
    const terms = String(text).toLowerCase().trim().split(/\s+/).filter(t => t.length > 0);

    return video => {
        const searchable = [
            video.title,
            video.original_title,
            video.actresses,
            video.number,
            video.maker,
            video.tags,
            video.release_date,
            video.path,
            video.director,
            video.series,
            video.label,
            video.user_tags,
            video.resolution_tier
        ].filter(Boolean).join(' ').toLowerCase();

        // 番號的正規化版本（移除空格和連字號）
        const numNorm = video.number ? video.number.toLowerCase().replace(/[\s\-]/g, '') : '';

        // 每個關鍵字都要匹配（AND 邏輯）
        return terms.every(term => {
            const termNorm = term.replace(/[\s\-]/g, '');
            // 番號模糊匹配
            if (numNorm && numNorm.includes(termNorm)) return true;
            // alias 展開 match：搜尋詞反查 alias group，任一 alias name 命中即可
            // hasOwn + Array.isArray：擋 Object.prototype 繼承鍵（constructor／__proto__），
            // 否則 termNames.some 會 TypeError → 牆停在舊結果（221c-fix-F1，樣板見 pill-filter _buildAliasSet）
            var termNames = (Object.prototype.hasOwnProperty.call(nameToGroup || {}, term)
                && Array.isArray(nameToGroup[term]))
                ? nameToGroup[term]
                : [term];
            if (termNames.some(function(n) { return searchable.includes(n.toLowerCase()); })) return true;
            // tag alias 展開：搜尋詞反查 tag alias group，任一同義 tag 命中即可（A3-4）
            var termTagNames = (Object.prototype.hasOwnProperty.call(tagToGroup || {}, term)
                && Array.isArray(tagToGroup[term]))
                ? tagToGroup[term]
                : null;
            if (termTagNames) {
                if (termTagNames.some(function(tn) { return searchable.includes(tn.toLowerCase()); })) return true;
            }
            return false;
        });
    };
}
