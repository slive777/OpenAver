/**
 * wall-logic.js — 影片牆右鍵選單純函式（TASK-233b-T2）
 *
 * 無 window／document／import。
 */

export function contextMenuVerdict({ shiftKey, button, pointerType, inEditable, onSelection, blocked, inChrome }) {
    if (shiftKey && button === 2) return 'native';
    if (inEditable || blocked || inChrome) return 'native';
    if (onSelection) return 'native';
    if (pointerType === 'touch') return 'touch';
    return 'menu';
}

export function contextMenuSource({ button, ctrlKey }) {
    if (button === 2) return 'mouse';
    if (button === 0 && ctrlKey) return 'ctrlclick';
    return 'keyboard';
}

export function wallMenuItems(kind) {
    if (kind === 'card') {
        return [{ id: 'rescrape', icon: 'bi-gear', labelKey: 'showcase.rescrape.entry_tooltip' }];
    }
    return [];
}

function clamp(val, min, max) {
    if (max < min) return min;
    return Math.min(Math.max(val, min), max);
}

export function placeWallMenu({ x, y, width, height, viewportWidth, viewportHeight, margin = 8 }) {
    const rawLeft = x + width > viewportWidth - margin ? x - width : x;
    const rawTop = y + height > viewportHeight - margin ? y - height : y;
    const left = clamp(rawLeft, margin, viewportWidth - margin - width);
    const top = clamp(rawTop, margin, viewportHeight - margin - height);
    return { left, top };
}

export function hitsSelection(x, y, rects) {
    if (!rects || !rects.length) return false;
    for (const r of rects) {
        if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) {
            return true;
        }
    }
    return false;
}
