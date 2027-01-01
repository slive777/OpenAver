// 組裝「真的頁面狀態」：直接載入該頁的 main.js（頁面實際用的 mergeState 清單），
// 只假造瀏覽器與網路。新增／搬動／改名分片都不必改測試；測試只看送出的請求、提示與畫面會用的欄位。
//
//   const page = await openPage('settings', (method, path, body) => 回應物件或 [狀態碼, 回應物件]);
//   await page.state.loadConfig();  page.sent('PUT', '/api/config')  page.toasts
//
// 同一個測試檔裡再開一次同一頁＝重新整理：localStorage／sessionStorage 留著，狀態是全新的。
import { register } from 'node:module';

register('../../pages/search/__tests__/alias-loader.mjs', import.meta.url);

const MAIN = { settings: '@/settings/main.js', showcase: '@/showcase/main.js', scanner: '@/scanner/main.js', search: '@/search/main.js' };
const COMPONENT = { search: 'searchPage' };
const factories = {};
let now = null;   // 目前開著的那一頁

function storage() {
    const data = new Map();
    return {
        getItem: (k) => (data.has(k) ? data.get(k) : null),
        setItem: (k, v) => data.set(k, String(v)),
        removeItem: (k) => data.delete(k),
        clear: () => data.clear(),
    };
}

// 同 Alpine $persist：讀 localStorage，之後每次寫欄位都存回去
function persist(initial) {
    return { as(key) {
        const value = { ...initial, ...JSON.parse(localStorage.getItem(key) || '{}') };
        return new Proxy(value, { set(t, k, v) { t[k] = v; localStorage.setItem(key, JSON.stringify(t)); return true; } });
    } };
}

const el = () => ({ dataset: {}, style: {}, classList: { add() {}, remove() {}, toggle() {}, contains: () => false }, addEventListener() {}, removeEventListener() {}, appendChild() {}, setAttribute() {}, insertAdjacentHTML() {}, querySelector: () => null, querySelectorAll: () => [] });
const clone = (v) => (v === undefined ? undefined : JSON.parse(JSON.stringify(v)));

Object.assign(globalThis, {
    window: globalThis, localStorage: storage(), sessionStorage: storage(),
    t: (key, params) => (params ? `${key} ${JSON.stringify(params)}` : key),
    addEventListener: (type, fn) => now?.listeners.push([type, fn]), removeEventListener() {}, dispatchEvent: (e) => now.events.push(e.type),
    history: { replaceState() {} },
    matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }),
    requestAnimationFrame: (fn) => setTimeout(fn, 0), scrollTo() {}, scrollY: 0, innerWidth: 1280, innerHeight: 800,
    Alpine: { data: (name, fn) => { factories[name] = fn; }, store: (name) => now.stores[name] },
    EventSource: class { constructor(url) { this.url = url; now.streams.push(this); } close() { this.closed = true; } },
    __registerPage: (hooks) => { now.hooks = hooks; },
    document: { ...el(), body: el(), documentElement: { ...el(), getAttribute: () => 'light' }, createElement: el, getElementById: () => null,
        addEventListener: (type, fn) => { if (type === 'alpine:init') fn(); } },
});
globalThis.fetch = async (url, { method = 'GET', body } = {}) => {
    const page = now;
    const call = { method, path: String(url), body: body === undefined ? undefined : JSON.parse(body) };
    page.calls.push(call);
    const reply = await page.server(method, call.path, call.body) ?? [404, { success: false }];
    const [status, data] = Array.isArray(reply) && typeof reply[0] === 'number' ? reply : [200, reply];
    return { ok: status < 400, status, json: async () => clone(data), text: async () => JSON.stringify(data), body: data?.stream };
};

export async function openPage(name, server = () => undefined, { dataset = {} } = {}) {
    const toasts = [];
    now = { server, toasts, calls: [], streams: [], events: [], listeners: [], hooks: null,
        stores: { toast: { show: (msg, type, _ms, action) => toasts.push({ msg, type, action }), hide() {} }, ui: {} },
        sent: (method, path) => now.calls.filter((c) => c.method === method && c.path.split('?')[0] === path) };
    globalThis.location = { pathname: '/', search: '', hash: '', href: 'http://x/', reload() {} };
    await import(MAIN[name]);
    now.state = factories[COMPONENT[name] || name].call({ $persist: persist });
    Object.assign(now.state, { $dispatch() {}, $watch() {}, $nextTick: async (fn) => fn?.(), $refs: { logOutput: el() }, $el: { ...el(), dataset } });
    return now;
}
