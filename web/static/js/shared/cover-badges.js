/**
 * cover-badges.js — 封面屬性 badge 命中計算（TASK-121c-T3；234b-T1 拆為 prepareBadges / badgesFor）
 *
 * 純函式，零 window / Alpine / DOM。快取與讀 config 是 state-base.js
 * coverBadges() 的事。
 */

import { mergeTagTokens, _buildAliasSet } from './pill-filter.js';
import { tierRank } from './resolution-tier.js';

/**
 * @param {Array|*} manifest
 * @param {{enabled?: boolean, items?: Object}|null|undefined} coverBadgesCfg
 * @returns {string[]}
 */
export function resolveEnabledIds(manifest, coverBadgesCfg) {
    if (!coverBadgesCfg || coverBadgesCfg.enabled !== true) return [];
    if (!Array.isArray(manifest)) return [];
    var items = coverBadgesCfg.items;
    var out = [];
    for (var i = 0; i < manifest.length; i++) {
        var rule = manifest[i];
        if (!rule) continue;
        // FE-JS-01：缺 id / undefined / true 皆視為開啟；只有 === false 才關
        if (items && items[rule.id] === false) continue;
        out.push(rule.id);
    }
    return out;
}

/**
 * 收集 matched 規則宣告的 supersedes id 集合。
 * supersedes 缺鍵或非陣列視為 []（FE-JS-01）。
 * @param {Array} rules
 * @returns {Set}
 */
function _supersededIds(rules) {
    var ids = new Set();
    for (var i = 0; i < rules.length; i++) {
        var sup = Array.isArray(rules[i].supersedes) ? rules[i].supersedes : [];
        for (var k = 0; k < sup.length; k++) {
            ids.add(sup[k]);
        }
    }
    return ids;
}

/**
 * 預先編譯已啟用的標章規則（aliasSet、media_probe rank），供 badgesFor 逐片查詢。
 * @param {Array|*} manifest
 * @param {Object} tagToGroup
 * @param {string[]|*} enabledIds
 * @returns {Array}
 */
export function prepareBadges(manifest, tagToGroup, enabledIds) {
    if (!Array.isArray(manifest) || manifest.length === 0) return [];
    if (!Array.isArray(enabledIds)) return [];
    var enabled = new Set(enabledIds);
    var prepared = [];
    for (var i = 0; i < manifest.length; i++) {
        var rule = manifest[i];
        if (!rule) continue;
        if (!enabled.has(rule.id)) continue;
        if (rule.source === 'media_probe') {
            prepared.push({ rule: rule, isMediaProbe: true, need: tierRank(rule.canonical_tag) });
            continue;
        }
        var values = [rule.canonical_tag].concat(rule.match_aliases || []);
        var aliasSet = new Set();
        for (var j = 0; j < values.length; j++) {
            _buildAliasSet(values[j], tagToGroup).forEach(function (t) {
                aliasSet.add(t);
            });
        }
        prepared.push({ rule: rule, isMediaProbe: false, aliasSet: aliasSet });
    }
    return prepared;
}

/**
 * 以 prepareBadges 的結果計算單片標章。順序：蓋過 → 排序 → 取 3。
 * @param {Object|null|undefined} video
 * @param {Array|*} prepared
 * @returns {{id: *, display_name: *}[]}
 */
export function badgesFor(video, prepared) {
    if (video == null) return [];
    if (!Array.isArray(prepared) || prepared.length === 0) return [];
    var tokens = null;
    var matched = [];
    for (var i = 0; i < prepared.length; i++) {
        var entry = prepared[i];
        var rule = entry.rule;
        // 198a-T4（CD-198a-9）：source 為 media_probe 的規則（4K）不看 tags／user_tags，
        // 改看實際解析度等級。兩側 rank 都必須 >= 0（null tier 與未知 canonical 同為 -1，不能互相命中）。
        // 顯示字用實際等級（8K 片顯示 8K），id 不變 → 設定頁的 4K 開關同時管 4K 與 8K。
        if (entry.isMediaProbe) {
            var have = tierRank(video.resolution_tier);
            if (have >= 0 && entry.need >= 0 && have >= entry.need) {
                matched.push(Object.assign({}, rule, { display_name: video.resolution_tier }));
            }
            continue;
        }
        if (tokens === null) tokens = mergeTagTokens(video);
        var aliasSet = entry.aliasSet;
        if (tokens.some(function (t) { return aliasSet.has(t); })) {
            matched.push(rule);
        }
    }
    var superseded = _supersededIds(matched);
    matched = matched.filter(function (r) { return !superseded.has(r.id); });
    matched.sort(function (a, b) { return a.display_order - b.display_order; });
    return matched.slice(0, 3).map(function (r) {
        return { id: r.id, display_name: r.display_name };
    });
}

/**
 * @param {Object|null|undefined} video
 * @param {Array|*} manifest
 * @param {Object} tagToGroup
 * @param {string[]|*} enabledIds
 * @returns {{id: *, display_name: *}[]}
 */
export function computeBadges(video, manifest, tagToGroup, enabledIds) {
    if (video == null) return [];
    return badgesFor(video, prepareBadges(manifest, tagToGroup, enabledIds));
}
