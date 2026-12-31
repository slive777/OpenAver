// TASK-199a-T1: shouldYieldVerticalWheel 真值表（影片固定文字區滾輪＝換片；其餘可捲區交還原生捲動）。
// harness 檔頭照 lb-full-error-pill.test.mjs；fake DOM 的 closest 真的評估模組內的 selector 字串。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.window.t = (key) => key;

const IMPORTMAP = {
    '@/settings/': 'pages/settings/',
    '@/shared/': 'shared/',
    '@/components/': 'components/',
    '@/search/': 'pages/search/',
    '@/showcase/': 'pages/showcase/',
    '@/scanner/': 'pages/scanner/',
};
const STATIC_JS_ROOT = pathToFileURL(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/',
).href;

const loaderCode = `
const IMPORTMAP = ${JSON.stringify(IMPORTMAP)};
const STATIC_JS_ROOT = ${JSON.stringify(STATIC_JS_ROOT)};
export async function resolve(specifier, context, nextResolve) {
    for (const [prefix, rel] of Object.entries(IMPORTMAP)) {
        if (specifier.startsWith(prefix)) {
            return nextResolve(STATIC_JS_ROOT + rel + specifier.slice(prefix.length), context);
        }
    }
    if (specifier.startsWith('@/')) {
        return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    }
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const { shouldYieldVerticalWheel } = await import('@/shared/lbx-wheel.js');

// 極小 selector 求值：逗號切多個選擇器；支援 `.class`、`[attr="val"]` 與對應的 `:not(...)`。
function matchSimple(node, part) {
    if (part.startsWith('.')) return node.classes.includes(part.slice(1));
    const attr = part.match(/^\[([\w-]+)="([^"]*)"\]$/);
    if (attr) return node.attrs?.[attr[1]] === attr[2];
    return false;
}

function matches(node, selector) {
    return selector.split(',').some((sel) => {
        const tokens = sel.trim().match(/:not\((?:\.[\w-]+|\[[\w-]+="[^"]*"\])\)|\.[\w-]+|\[[\w-]+="[^"]*"\]/g) || [];
        return tokens.length > 0 && tokens.every((tok) => (tok.startsWith(':not(')
            ? !matchSimple(node, tok.slice(5, -1))
            : matchSimple(node, tok)));
    });
}

function el(classes, parent = null, metrics = {}) {
    const node = { classes, parent, overflowY: 'visible', ...metrics };
    node.closest = (selector) => {
        for (let n = node; n; n = n.parent) if (matches(n, selector)) return n;
        return null;
    };
    return node;
}

// 模組裡以全域 getComputedStyle 讀 overflow-y；fake 讀節點上的 overflowY。
globalThis.getComputedStyle = (node) => ({ overflowY: node.overflowY });

test('shouldYieldVerticalWheel：只有「可捲且真的溢出」或女優／浮層才交還原生捲動', async (t) => {
    await t.test('影片 .lbx-meta 不溢出（閘內固定高度）→ false：滾輪換片', () => {
        const meta = el(['lightbox-metadata', 'lbx-meta'], null, { overflowY: 'auto', scrollHeight: 222, clientHeight: 222 });
        assert.equal(shouldYieldVerticalWheel(el(['lb-header'], meta)), false);
    });
    await t.test('女優 .lightbox-metadata（無 .lbx-meta）→ true：滾輪捲資料欄', () => {
        const meta = el(['lightbox-metadata'], null, { overflowY: 'auto', scrollHeight: 900, clientHeight: 300 });
        assert.equal(shouldYieldVerticalWheel(el(['lb-row'], meta)), true);
    });
    await t.test('影片 .lbx-meta 可捲且溢出（閘外矮視窗）→ true：滾輪捲文字', () => {
        const meta = el(['lightbox-metadata', 'lbx-meta'], null, { overflowY: 'auto', scrollHeight: 640, clientHeight: 180 });
        assert.equal(shouldYieldVerticalWheel(el(['lb-row'], meta)), true);
    });
    await t.test('.lbx-pop 後代 → true：滾輪捲浮層', () => {
        const pop = el(['lbx-pop'], el(['lightbox-content']));
        assert.equal(shouldYieldVerticalWheel(el(['lbx-pop-body'], pop)), true);
    });
});

// TASK-199b-T4: 女優資料區（.lbx-ap-meta）平常 overflow:hidden＝捲不動，滾輪必須換人；展開後可捲且真溢出才交還。
test('test_wheel_yield_actress_data_area：女優資料區只有「展開且真溢出」才交還原生捲動', () => {
    const cls = ['lightbox-metadata', 'actress-lightbox-meta', 'lbx-ap-meta'];
    const collapsed = el(cls, null, { overflowY: 'hidden', scrollHeight: 400, clientHeight: 222 });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-ap-chips'], collapsed)), false);
    const expandedOverflow = el(cls, null, { overflowY: 'auto', scrollHeight: 400, clientHeight: 222 });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-ap-chips'], expandedOverflow)), true);
    const expandedFits = el(cls, null, { overflowY: 'auto', scrollHeight: 222, clientHeight: 222 });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-ap-chips'], expandedFits)), false);
});

test('test_wheel_over_title_pop_switches_video', () => {
    const content = el(['lightbox-content']);
    const titlePop = el(['lbx-pop'], content, { attrs: { 'data-kind': 'title' } });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-pop-text'], titlePop)), false);
    const otitlePop = el(['lbx-pop'], content, { attrs: { 'data-kind': 'otitle' } });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-pop-text'], otitlePop)), false);
    const infoPop = el(['lbx-pop'], content, { attrs: { 'data-kind': 'info' } });
    assert.equal(shouldYieldVerticalWheel(el(['lbx-pop-info'], infoPop)), true);
    const barePop = el(['lbx-pop'], content);
    assert.equal(shouldYieldVerticalWheel(el(['lbx-pop-body'], barePop)), true);
});
