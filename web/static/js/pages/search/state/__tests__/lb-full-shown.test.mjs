import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
register(new URL('../../__tests__/alias-loader.mjs', import.meta.url), import.meta.url);
const { searchStateResultCard } = await import('../result-card.js');

test('lb-full-shown-stale', (t) => {
    const previous = globalThis.location;
    t.after(() => { globalThis.location = previous; });
    globalThis.location = { href: 'http://127.0.0.1:8000/search' };
    const state = { ...searchStateResultCard(), lbFullLoadedUrl: 'http://127.0.0.1:8000/api/proxy-image?url=A', lbFullSrc() { return '/api/proxy-image?url=B'; } };
    assert.equal(state.lbFullShown(), false);
});

test('lb-full-shown-match', (t) => {
    const previous = globalThis.location;
    t.after(() => { globalThis.location = previous; });
    globalThis.location = { href: 'http://127.0.0.1:8000/search' };
    const state = { ...searchStateResultCard(), lbFullLoadedUrl: 'http://127.0.0.1:8000/api/proxy-image?url=A', lbFullSrc() { return '/api/proxy-image?url=A'; } };
    assert.equal(state.lbFullShown(), true);
});
