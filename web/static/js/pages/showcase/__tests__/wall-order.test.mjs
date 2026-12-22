import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.localStorage = { getItem: () => null, removeItem() {} };
globalThis.window = globalThis;
window.t = (key) => key;
window.location = { pathname: '/showcase', search: '' };
window.history = { replaceState() {} };
globalThis.document = { querySelector: () => null };
const root = pathToFileURL(path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/').href;
register(`data:text/javascript,${encodeURIComponent(`export async function resolve(s,c,next) { const m={'@/showcase/':'pages/showcase/','@/shared/':'shared/','@/components/':'components/'}; for (const [p,r] of Object.entries(m)) if(s.startsWith(p)) return next(${JSON.stringify(root)}+r+s.slice(p.length),c); return next(s,c); }`)}`, import.meta.url);
const base = await import('../state-base.js');
const { stateVideos } = await import('../state-videos.js');
const { stateHiddenSources } = await import('../state-hidden-sources.js');
const make = (n) => Array.from({ length: n }, (_, i) => ({ path: `/v/${i}`, number: String(i).padStart(3, '0'), title: String(i).padStart(3, '0') }));
const order = () => base._filteredVideos.map(v => v.path);
const paths = (items) => items.map(v => v.path);
function setup(items) {
    base._setAllVideos(items); base._setVideos(items); base._setVideosReady(true);
    return Object.assign({}, base.stateBase.call({ $persist: o => ({ as: () => o }) }), stateVideos(), stateHiddenSources(), {
        mode: 'list', perPage: 0, page: 1, pills: [], search: '', sort: 'title', order: 'asc',
        $nextTick(fn) { fn(); }, _reconcileHeroCard() {},
    });
}
const response = items => ({ ok: true, json: async () => ({ success: true, videos: structuredClone(items), sources: [] }) });

test('wall_order_kept_on_refilter', async () => {
    const items = make(24), c = setup(items);
    items[1].title = items[0].title;
    c.applyFilterAndSort(true); c.applyFilterAndSort(true); assert.deepEqual(order(), paths(items));
    items[2].title = 'zzz';
    c.applyFilterAndSort(true); assert.deepEqual(order(), paths(items));
    c.sort = 'random'; c.applyFilterAndSort(true, { reorder: true });
    const frozen = order(); base._videos.splice(3, 1); c.applyFilterAndSort(true);
    assert.deepEqual(order(), frozen.filter(p => p !== '/v/3'));
    const oldFetch = globalThis.fetch;
    try {
        globalThis.fetch = async () => ({ ok: false, status: 500 });
        await c.fetchVideos(); c.applyFilterAndSort(true);
        globalThis.fetch = async () => response(items.filter(v => v.path !== '/v/3').map(v => ({ ...v })));
        await c.retry(); assert.deepEqual(order(), frozen.filter(p => p !== '/v/3'));
    } finally { globalThis.fetch = oldFetch; }
});

test('wall_order_inserts_new_works', () => {
    const items = make(4), c = setup(items);
    c.applyFilterAndSort(true); items[0].title = 'zzz';
    const extra = { path: '/new', title: '001a' }; base._videos.push(extra);
    c.applyFilterAndSort(true); assert.deepEqual(order(), ['/v/0', '/new', '/v/1', '/v/2', '/v/3']);
    c.sort = 'random'; c.applyFilterAndSort(true, { reorder: true });
    const frozen = order(); base._videos.push({ path: '/later', title: '000' });
    c.applyFilterAndSort(true); assert.deepEqual(order(), [...frozen, '/later']);
});

test('wall_order_changed_file_takes_position', async () => {
    const items = make(5), c = setup(items); c.applyFilterAndSort(true);
    const oldFetch = globalThis.fetch;
    try {
        const moved = items.map(v => ({ ...v })); moved[3].path = '/new'; moved[3].title = 'zzz';
        globalThis.fetch = async () => ({ ok: false, status: 500 });
        await c._reloadWallKeepLightbox(null, { changedFrom: '/v/3', changedPath: '/new' });
        c.applyFilterAndSort(true);
        globalThis.fetch = async () => response(moved);
        await c.retry();
        assert.deepEqual(order(), ['/v/0', '/v/1', '/v/2', '/new', '/v/4']);
        const merged = [moved[0], { versions: [moved[1], moved[3]] }, moved[2], moved[4]];
        globalThis.fetch = async () => response(merged);
        await c._reloadWallKeepLightbox('/v/0', { changedPath: '/new' });
        assert.deepEqual(order(), ['/v/0', '/v/2', '/v/1', '/v/4']);
        globalThis.fetch = async () => response(moved);
        await c._reloadWallKeepLightbox(null, { changedPath: '/new' });
        assert.deepEqual(order(), ['/v/0', '/v/2', '/new', '/v/1', '/v/4']);
    } finally { globalThis.fetch = oldFetch; }
});

test('wall_order_reorders_on_user_action', () => {
    const items = make(4), c = setup(items); c.applyFilterAndSort(true);
    c.order = 'desc'; c.applyFilterAndSort(true, { reorder: true });
    assert.deepEqual(order(), paths(items).reverse());
});
