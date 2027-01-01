import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';

globalThis.window = globalThis;
register(new URL('./alias-loader.mjs', import.meta.url), import.meta.url);
const { searchStateNavigation } = await import('../state/navigation.js');
const { searchStateGridMode } = await import('../state/grid-mode.js');
const { searchStateWishlist } = await import('../state/wishlist.js');
const { stateLightboxPop } = await import('../../showcase/state-lightbox-pop.js');

function selectorMatches(classes, selector) {
    return selector.split(',').some((sel) => {
        const cls = sel.trim();
        return cls.startsWith('.') && classes.includes(cls.slice(1));
    });
}

function makeTarget(classes) {
    return {
        matches: (selector) => selectorMatches(classes, selector),
        closest: (selector) => (selectorMatches(classes, selector) ? {} : null),
    };
}

test('test_lbx_search_esc_closes_pop_before_lightbox', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    globalThis.document = { activeElement: { tagName: 'DIV' } };
    const calls = [];
    const fake = { ...searchStateNavigation(), lightboxOpen: true, lbxPop: { kind: 'info' },
        lbxPopClose(options) { calls.push(['pop', options]); this.lbxPop = null; },
        closeLightbox() { calls.push(['lightbox']); } };
    let prevented = 0;
    const event = { key: 'Escape', preventDefault() { prevented++; } };
    fake.handleKeydown(event);
    assert.deepEqual(calls, [['pop', { restoreFocus: true }]]);
    assert.equal(prevented, 1);
    fake.handleKeydown(event);
    assert.deepEqual(calls, [['pop', { restoreFocus: true }], ['lightbox']]);
});

test('test_lbx_search_backdrop_swallow_after_pop_close', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    let clicks = 0, closes = 0;
    globalThis.document = { elementFromPoint: () => ({ closest: () => ({ click() { clicks++; } }) }) };
    const fake = { ...searchStateGridMode(), _lbxPopSwallowClick: true, closeLightbox() { closes++; } };
    const event = { target: { closest: () => null }, currentTarget: { style: {} } };
    fake.handleLightboxBackdropClick(event);
    assert.equal(clicks, 0);
    assert.equal(closes, 0);
    assert.equal(fake._lbxPopSwallowClick, false);
    fake.lbxStillsActive = () => true;
    fake.handleLightboxBackdropClick(event);
    assert.equal(closes, 1);
    assert.equal(clicks, 0);
    fake.lbxStillsActive = () => false;
    fake.handleLightboxBackdropClick(event);
    assert.equal(clicks, 1);
});


test('test_lbx_wishlist_esc_closes_pop_before_lightbox', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    globalThis.document = { activeElement: { tagName: 'DIV' } };
    const calls = [];
    const fake = { ...searchStateNavigation(), wishlistLightboxOpen: true, lbxPop: { kind: 'info' },
        lbxPopClose(options) { calls.push(['pop', options]); this.lbxPop = null; },
        closeWishlistLightbox() { calls.push(['lightbox']); } };
    const event = { key: 'Escape', preventDefault() {} };
    fake.handleKeydown(event);
    assert.deepEqual(calls, [['pop', { restoreFocus: true }]]);
    fake.handleKeydown(event);
    assert.deepEqual(calls, [['pop', { restoreFocus: true }], ['lightbox']]);
});

test('test_lbx_wishlist_backdrop_swallow_after_pop_close', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    globalThis.document = { activeElement: { tagName: 'DIV' } };
    let closes = 0;
    const fake = { ...searchStateWishlist(), _lbxPopSwallowClick: true, closeWishlistLightbox() { closes++; } };
    fake.handleWishlistBackdropClick({});
    assert.equal(closes, 0);
    assert.equal(fake._lbxPopSwallowClick, false);
    fake.handleWishlistBackdropClick({});
    assert.equal(closes, 1);
});

test('test_backdrop_press_in_box_search', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    let clicks = 0, closes = 0;
    globalThis.document = { elementFromPoint: () => ({ closest: () => ({ click() { clicks++; } }) }) };
    const fake = {
        ...searchStateGridMode(),
        ...stateLightboxPop(),
        lbxStillsActive: () => true,
        closeLightbox() { closes++; },
    };
    assert.equal(fake.lbxPop, null);
    const backdropClick = () => ({ target: { closest: () => null }, currentTarget: { style: {} } });

    fake.lbxPopOnPointerDown({ target: makeTarget(['lb-title', 'lightbox-content']) });
    fake.handleLightboxBackdropClick(backdropClick());
    assert.equal(closes, 0);
    assert.equal(clicks, 0);

    // control: press outside box → backdrop click closes lightbox
    fake.lbxPopOnPointerDown({ target: makeTarget(['showcase-lightbox']) });
    fake.handleLightboxBackdropClick(backdropClick());
    assert.equal(closes, 1);
});

test('test_backdrop_press_in_box_wishlist', (t) => {
    const previousDocument = globalThis.document;
    t.after(() => { globalThis.document = previousDocument; });
    globalThis.document = { activeElement: { tagName: 'DIV' } };
    let closes = 0;
    const fake = {
        ...searchStateWishlist(),
        ...stateLightboxPop(),
        closeWishlistLightbox() { closes++; },
    };
    assert.equal(fake.lbxPop, null);
    const backdropClick = () => ({ target: { closest: () => null } });

    fake.lbxPopOnPointerDown({ target: makeTarget(['lb-title', 'lightbox-content']) });
    fake.handleWishlistBackdropClick(backdropClick());
    assert.equal(closes, 0);

    // control: press outside box → backdrop click closes wishlist lightbox
    fake.lbxPopOnPointerDown({ target: makeTarget(['showcase-lightbox']) });
    fake.handleWishlistBackdropClick(backdropClick());
    assert.equal(closes, 1);
});
