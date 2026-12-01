import { test, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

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

const initialGlobals = Object.getOwnPropertyDescriptors(globalThis);
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
const { stateActress } = await import('../state-actress.js');
const { stateBase, _setActresses, _filteredActresses } = await import('../state-base.js');
const { stateVideos } = await import('../state-videos.js');
const { stateLightbox } = await import('../state-lightbox.js');
for (const key of ['window', 'localStorage', 'pathToDisplay']) {
    if (initialGlobals[key]) Object.defineProperty(globalThis, key, initialGlobals[key]); else delete globalThis[key];
}


let saved;
beforeEach(() => {
    saved = Object.fromEntries(['window','t','Alpine','localStorage','requestAnimationFrame','addEventListener','removeEventListener','scrollTo','scrollY','document','location','history','matchMedia'].map(k => [k, Object.getOwnPropertyDescriptor(globalThis, k)]));
    globalThis.window = globalThis;
    globalThis.t = (key, p) => p ? key + '|' + p.op + p.tier : key;
    globalThis.Alpine = { store: () => ({ toolbarOpen: false, showcaseHasSearch: false }) };
    globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
    globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
    globalThis.addEventListener = () => {};
    globalThis.removeEventListener = () => {};
    globalThis.scrollTo = () => {};
    globalThis.scrollY = 0;
    globalThis.document = { querySelector: () => null, body: { classList: { add() {}, remove() {} } } };
    globalThis.location = { pathname: '/showcase', search: '' };
    globalThis.history = { replaceState() {} };
    globalThis.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
});
afterEach(() => {
    for (const [key, descriptor] of Object.entries(saved)) {
        if (descriptor) Object.defineProperty(globalThis, key, descriptor); else delete globalThis[key];
    }
});
function makeComponent(overrides) {
    const base = stateBase.call({ $persist: (obj) => ({ as: () => obj }) });
    const videos = stateVideos();
    const lightbox = stateLightbox();
    const actress = stateActress();
    const c = Object.assign({}, base, videos, lightbox, actress, {
        actressSearch: '',
        actressSort: 'video_count',
        actressOrder: 'desc',
        sortFlipCalls: 0,
        lightboxOpen: false,
        closeLightbox() {},
        saveState() {},
        _clearPreciseMatch() {},
        _reconcileHeroCard() {},
        _animateFilter() {},
        _getActiveGrid() { return null; },
        _resetPicker() {},
        _resetMask() {},
        $nextTick(fn) { if (typeof fn === 'function') fn(); },
        $watch() {},
        _sortWithFlip(fn) {
            c.sortFlipCalls++;
            if (typeof fn === 'function') fn();
        },
    }, overrides);
    if (!Array.isArray(c.actressPills)) c.actressPills = [];
    if (!Array.isArray(c.pills)) c.pills = [];
    _setActresses([{ name: 'seed', is_favorite: false }]);
    return c;
}

function makeKeyEvent(key, { tagName = 'BODY', preventDefault = null } = {}) {
    let prevented = false;
    const e = {
        key,
        target: { tagName },
        preventDefault() {
            prevented = true;
            if (typeof preventDefault === 'function') preventDefault();
        },
        stopPropagation() {},
        get defaultPrevented() { return prevented; },
    };
    return e;
}


function seed() {
    _setActresses([0, 1, 2, 3].map((rating) => ({ name: String(rating), user_rating: rating, age: rating < 2 ? 20 : 30 })));
}
function names() { return _filteredActresses.map(a => a.name).sort(); }

test('[T8-funnel] 漏斗切換與移除，女優分片獨立可用', () => {
    const c = makeComponent(); seed(); c.actressPage = 3;
    c.toggleActressPickPill();
    assert.deepEqual(names(), ['1', '2', '3']); assert.equal(c.actressPage, 1);
    c.toggleActressPickPill(); assert.deepEqual(names(), ['0', '1', '2', '3']);
    c.toggleActressPickPill(); c._pillPopoverEnabled = true; c._toggleActressPickEditor(c.actressPills[0]);
    c.removeActressPill('pick', '1'); assert.equal(c._actressPickEditor, null); assert.equal(names().length, 4);
    const solo = Object.assign({}, stateBase.call({ $persist: (v) => ({ as: () => v }) }), stateActress(), { saveState() {}, $nextTick(fn) { fn(); } });
    solo._pillPopoverEnabled = true; solo.toggleActressPickPill(); solo._toggleActressPickEditor(solo.actressPills[0]);
    solo._applyActressPickTier('2'); assert.equal(solo.actressPickTierList().length, 3);
    assert.ok(solo._actressPillDisplayText(solo.actressPills[0]));
});

test('[T8-apply-ops] 選擇運算子與等級立即篩選', () => {
    const c = makeComponent(); seed(); c._pillPopoverEnabled = true; c.toggleActressPickPill();
    for (const [op, tier, expected] of [['>=','2',['2','3']], ['=','1',['1']], ['<=','2',['1','2']]]) {
        c._toggleActressPickEditor(c.actressPills[0]); c._applyActressPickTier(tier);
        c.actressPage = 3; c._toggleActressPickEditor(c.actressPills[0]); c._applyActressPickOp(op);
        assert.equal(c._actressPickEditor, null); assert.equal(c.actressPage, 1); assert.deepEqual(names(), expected);
        assert.ok(c._actressPillDisplayText(c.actressPills[0]).includes('showcase.pick.chip_tier'));
    }
});

test('[T8-narrow-gate] 窄螢幕維持其他浮層', () => {
    const c = makeComponent(); c._pillPopoverEnabled = false; c._pillEditor = { dim: 'age' };
    c._toggleActressPickEditor({ dim: 'pick', value: '1' });
    assert.equal(c._actressPickEditor, null); assert.deepEqual(c._pillEditor, { dim: 'age' });
});

test('[T8-exclusive] 浮層互斥、Esc 與模式切換全清', () => {
    const c = makeComponent(); c._pillPopoverEnabled = true; assert.equal(c._actressPickEditor, null);
    const pick = { dim: 'pick', value: '1' }, age = { dim: 'age', op: '=', value: '30' };
    c._toggleActressPickEditor(pick); c._togglePillEditor(age); assert.equal(c._actressPickEditor, null);
    c._toggleActressPickEditor(pick); assert.equal(c._pillEditor, null);
    const slots = ['_pillEditor','_actressPickEditor','_releaseEditor','_resolutionEditor','_pickEditor'];
    for (const slot of slots) {
        c[slot] = {}; c._teardownPillEditors(); for (const s of slots) assert.equal(c[s], null);
        c[slot] = {}; c.lightboxOpen = true; const e = makeKeyEvent('Escape'); c.handleKeydown(e);
        assert.equal(c[slot], null); assert.equal(c.lightboxOpen, true); assert.equal(e.defaultPrevented, true);
    }
    c._toggleActressPickEditor(pick); c.toggleActressMode(); for (const s of slots) assert.equal(c[s], null);
});

test('[T8-stack] 年齡與精選條件同時生效且互不覆寫', () => {
    const c = makeComponent(); seed(); c._pillPopoverEnabled = true;
    c.addActressPill('age', '30'); c.toggleActressPickPill(); assert.deepEqual(names(), ['2','3']);
    c._toggleActressPickEditor(c.actressPills.find(p => p.dim === 'pick')); c._applyActressPickTier('3');
    assert.deepEqual(names(), ['3']); assert.equal(c.actressPills.find(p => p.dim === 'age').value, '30');
    c.addActressPill('age', '20'); assert.equal(c.actressPills.find(p => p.dim === 'pick').value, '3'); assert.deepEqual(names(), []);
});
