import { test } from 'node:test';
import assert from 'node:assert/strict';

const { afterAlpinePatch } = await import('../same-beat.js');

test('afterAlpinePatch runs after the Alpine patch and its watch callbacks, before any timer', async () => {
    const order = [];
    queueMicrotask(() => {
        order.push('flush');
        queueMicrotask(() => { order.push('watch'); });
    });
    afterAlpinePatch(() => { order.push('fn'); });
    await new Promise((resolve) => setTimeout(() => { order.push('timer'); resolve(); }, 0));
    const flush = order.indexOf('flush'), watch = order.indexOf('watch'), fn = order.indexOf('fn'), timer = order.indexOf('timer');
    assert.ok(flush >= 0);
    assert.ok(watch >= 0);
    assert.ok(fn >= 0);
    assert.ok(timer >= 0);
    assert.ok(flush < watch);
    assert.ok(watch < fn);
    assert.ok(fn < timer);
});
