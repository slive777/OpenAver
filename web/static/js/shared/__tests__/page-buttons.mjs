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
export function buttons(page, name, label, scope = {}) {
    const found = [];
    (function walk(node) {
        if (hidden(node, page.state, scope)) return;
        if (clickOf(node) !== undefined && nameOf(node, page.state, scope) === label) found.push(node);
        (node.content?.childNodes || node.childNodes || []).forEach(walk);
    })(tree(name));
    return found;
}

/** 按下去。文案對不到剛好一顆就紅（改了文案或多了一顆同名的，都該回來看一眼）。 */
export async function press(page, name, label, scope = {}) {
    const hit = buttons(page, name, label, scope);
    if (hit.length !== 1) throw new Error(`畫面上寫著「${label}」的按鈕有 ${hit.length} 顆`);
    await run(`return (async () => { ${clickOf(hit[0])} })()`, page.state, scope);
}
