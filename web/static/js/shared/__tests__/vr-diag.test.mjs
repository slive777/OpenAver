// T4a-D1 diagnostic parse / capture / badge.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseDiag, captureDiag, diagBadge } from '../vr/vr-diag.js';

const DEFAULT = { preUpload: true, freeze: true, hudOverTray: false, oldTray: false, aa: true };

test('T4a-D1', () => {
    assert.deepEqual(parseDiag('', null), DEFAULT);
    assert.deepEqual(parseDiag('', ''), DEFAULT);
    assert.deepEqual(parseDiag('?vrdiag=no-init', null), { ...DEFAULT, preUpload: false });
    assert.deepEqual(parseDiag('?vrdiag=no-freeze', null), { ...DEFAULT, freeze: false });
    assert.deepEqual(parseDiag('?vrdiag=hud-on', null), { ...DEFAULT, hudOverTray: true });
    assert.deepEqual(parseDiag('?vrdiag=old-tray', null), { ...DEFAULT, oldTray: true });
    assert.deepEqual(parseDiag('?vrdiag=aa-off', null), { ...DEFAULT, aa: false });
    assert.deepEqual(
        parseDiag('?vrdiag=no-init,aa-off,hud-on', null),
        { preUpload: false, freeze: true, hudOverTray: true, oldTray: false, aa: false },
    );
    assert.deepEqual(parseDiag('?vrdiag=unknown,zzz', null), DEFAULT);
    // URL wins over stored
    assert.deepEqual(parseDiag('?vrdiag=aa-off', 'no-init'), { ...DEFAULT, aa: false });
    // stored used when URL has no vrdiag
    assert.deepEqual(parseDiag('', 'no-init'), { ...DEFAULT, preUpload: false });
    assert.deepEqual(parseDiag('?other=1', 'hud-on,old-tray'), {
        ...DEFAULT, hudOverTray: true, oldTray: true,
    });

    assert.equal(diagBadge(DEFAULT), '');
    assert.equal(diagBadge({ ...DEFAULT, aa: false }), 'D:AA0');
    assert.equal(diagBadge({ ...DEFAULT, preUpload: false }), 'D:NI');
    assert.equal(diagBadge({ ...DEFAULT, freeze: false }), 'D:NF');
    assert.equal(diagBadge({ ...DEFAULT, hudOverTray: true }), 'D:HU');
    assert.equal(diagBadge({ ...DEFAULT, oldTray: true }), 'D:OT');
    assert.equal(
        diagBadge({ preUpload: false, freeze: false, hudOverTray: true, oldTray: true, aa: false }),
        'D:AA0,NI,NF,HU,OT',
    );

    const writes = [];
    const storage = {
        setItem(k, v) { writes.push(['set', k, v]); },
        removeItem(k) { writes.push(['rm', k]); },
        getItem() { return null; },
    };
    captureDiag('?vrdiag=reset', storage);
    assert.deepEqual(writes, [['rm', 'oa-vr-diag']]);
    writes.length = 0;
    captureDiag('?vrdiag=no-init,aa-off', storage);
    assert.equal(writes.length, 1);
    assert.equal(writes[0][0], 'set');
    assert.equal(writes[0][1], 'oa-vr-diag');
    assert.equal(writes[0][2], 'aa-off,no-init');
    writes.length = 0;
    captureDiag('?vrdiag=unknown', storage);
    assert.equal(writes.length, 0);
    writes.length = 0;
    captureDiag('', storage);
    assert.equal(writes.length, 0);
    // storage exceptions swallowed
    captureDiag('?vrdiag=reset', {
        removeItem() { throw new Error('no'); },
        setItem() { throw new Error('no'); },
    });
});
