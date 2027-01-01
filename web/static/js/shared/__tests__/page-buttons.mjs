// 按「畫面上寫著某個文案」的按鈕：展開真的模板，找出看得到、而且文案對得上的那顆，
// 在真的頁面狀態上跑它自己的點擊運算式。抓的是「按鈕接到另一個存在、但錯的功能」。
// 只看 x-if／x-show、文字、aria-label、title；不是瀏覽器，量不到樣式、焦點、事件冒泡。
import { fileURLToPath } from 'node:url';
import { Expander } from '../../../../../scripts/lib/jinja-lite.mjs';
import { parseHtml } from '../../../../../scripts/lib/binding-scope.mjs';

const TEMPLATES = fileURLToPath(new URL('../../../../templates', import.meta.url));

// 守衛用的展開器會丟掉 {{ t('…') }}；這裡要拿它認按鈕，所以留下文案 key
class WithLabels extends Expander {
    renderExpr(n, ctx) {
        const key = n.body.match(/^t\(\s*['"]([^'"]+)/);
        if (!key) return super.renderExpr(n, ctx);
        ctx.out.push(key[1] + '\n'.repeat(n.raw.split('\n').length - 1), ctx.tpl.rel, n.line, ctx.via);
    }
}

const trees = {};
const tree = (name) => (trees[name] ??= parseHtml(new WithLabels(TEMPLATES).expandEntry(`${name}.html`).text).doc);
const attr = (node, name) => node.attrs?.find((a) => a.name === name)?.value;
const clickOf = (node) => node.attrs?.find((a) => /^(@|x-on:)click(\.|$)/.test(a.name) && !a.name.includes('outside'))?.value;

function run(code, state, scope, asValue) {
    return new Function('$data', '$scope', `with ($data) { with ($scope) { ${asValue ? `return (${code})` : code} } }`)(state, scope);
}
function value(code, state, scope) {
    try { return run(code, state, scope, true); } catch { return undefined; }   // 用到迴圈變數的，這裡算不出來
}

function hidden(node, state, scope) {
    const gate = attr(node, 'x-if') ?? attr(node, 'x-show');
    return gate !== undefined && !value(gate, state, scope);
}

// 按鈕的名字：aria-label，沒有就看裡面的字，再沒有看 title
function nameOf(node, state, scope) {
    const read = (n, plain, bound) => attr(n, plain) ?? (attr(n, bound) && value(attr(n, bound), state, scope));
    const text = (n) => (n.nodeName === '#text' ? n.value : hidden(n, state, scope) ? '' : attr(n, 'x-text') ? String(value(attr(n, 'x-text'), state, scope) ?? '') : (n.childNodes || []).map(text).join(''));
    return String(read(node, 'aria-label', ':aria-label') || text(node).trim() || read(node, 'title', ':title') || '').trim();
}

/** 目前看得到、文案是 label（i18n key）的按鈕；scope 放 x-for 的迴圈變數。 */
function matches(page, name, label, requested) {
    const found = [];
    function walk(node, scope) {
        const loop = attr(node, 'x-for');
        if (loop !== undefined) {
            const match = loop.match(/^\s*(?:([\w$]+)|\(\s*([\w$]+)\s*,\s*([\w$]+)\s*\))\s+in\s+(.+)\s*$/);
            if (!match) throw new Error(`無法解析 x-for: ${loop}`);
            const item = match[1] || match[2];
            const index = match[3];
            let list = run(match[4], page.state, scope, true);
            if (typeof list === 'number') list = Array.from({ length: list }, (_, i) => i + 1);
            if (!Array.isArray(list)) throw new Error(`x-for 清單無效: ${loop}`);
            list.forEach((entry, i) => {
                const next = { ...scope, [item]: entry, ...(index ? { [index]: i } : {}) };
                if (Object.hasOwn(requested, item) && requested[item] !== entry) return;
                if (index && Object.hasOwn(requested, index) && requested[index] !== i) return;
                if (!hidden(node, page.state, next)) (node.content?.childNodes || node.childNodes || []).forEach((child) => walk(child, next));
            });
            return;
        }
        if (hidden(node, page.state, scope)) return;
        if (clickOf(node) !== undefined && nameOf(node, page.state, scope) === label) found.push({ node, scope });
        (node.content?.childNodes || node.childNodes || []).forEach((child) => walk(child, scope));
    }
    walk(tree(name), requested);
    return found;
}

export function buttons(page, name, label, scope = {}) {
    return matches(page, name, label, scope).map((hit) => hit.node);
}

/** 按下去。文案對不到剛好一顆就紅。 */
export async function press(page, name, label, scope = {}) {
    const hit = matches(page, name, label, scope);
    if (hit.length !== 1) throw new Error(`畫面上寫著「${label}」的按鈕有 ${hit.length} 顆`);
    const { node, scope: actual } = hit[0];
    if (attr(node, 'disabled') !== undefined || [':disabled', 'x-bind:disabled'].some((key) => attr(node, key) !== undefined && value(attr(node, key), page.state, actual))) {
        throw new Error(`畫面上寫著「${label}」的按鈕已停用`);
    }
    await run(`return (async () => { ${clickOf(node)} })()`, page.state, actual);
}
