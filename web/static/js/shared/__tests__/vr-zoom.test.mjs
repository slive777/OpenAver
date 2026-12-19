import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_VIEW } from '../vr/vr-view.js';
import { zoomLabel, resetZoom, createZoomFeedback, ZOOM_HINT_MS } from '../vr/vr-zoom.js';

test('T1-zoom-label', () => {
    for (const vr of [true, false]) assert.deepEqual(zoomLabel(DEFAULT_VIEW, vr), { text: '100%', off: false });
    assert.deepEqual(zoomLabel({ ...DEFAULT_VIEW, Z: 1.003 }, true), { text: '101%', off: true });
    assert.deepEqual(zoomLabel({ ...DEFAULT_VIEW, Z: 0.996 }, true), { text: '99%', off: true });
    assert.deepEqual(zoomLabel({ ...DEFAULT_VIEW, W: DEFAULT_VIEW.W * 1.2 }, false), { text: '120%', off: true });
});
test('T1-zoom-reset', () => {
    const view = { curve: 1, W: 5, Z: 1.2, swap: true };
    assert.deepEqual(resetZoom(view, true), { ...view, Z: DEFAULT_VIEW.Z });
    assert.deepEqual(resetZoom(view, false), { ...view, W: DEFAULT_VIEW.W });
    assert.deepEqual(view, { curve: 1, W: 5, Z: 1.2, swap: true });
});
test('T1-zoom-throttle', () => {
    const feedback = createZoomFeedback();
    let previous = feedback.read(DEFAULT_VIEW, true, 0).text, changes = 0, view;
    for (let now = 16; now <= 2000; now += 16) {
        view = { ...DEFAULT_VIEW, Z: 1 + now / 1000 };
        feedback.touch(now);
        const result = feedback.read(view, true, now);
        if (result.text !== previous) changes++;
        previous = result.text;
    }
    assert.ok(changes > 0 && changes <= 20, `changes=${changes}`);
    for (let now = 2016; now <= 2128; now += 16) previous = feedback.read(view, true, now).text;
    assert.equal(previous, zoomLabel(view, true).text);
    assert.equal(feedback.read(view, true, 2000 + ZOOM_HINT_MS + 16).hint, null);
});

test('T2a-zoom-step 格線回到精確 100% 並保留其他欄位', async () => {
    const { zoomStepView } = await import('../vr/vr-zoom.js');
    let v = { ...DEFAULT_VIEW, W: DEFAULT_VIEW.W * 0.36, Z: 1.2, curve: 1 };
    for (let i = 0; i < 4; i++) v = zoomStepView(v, false, 1);
    assert.equal(v.W, DEFAULT_VIEW.W); assert.deepEqual(v, { ...DEFAULT_VIEW, Z: 1.2, curve: 1 });
    for (const z of [1.04, 0.96, 1.003]) {
        const start = { ...DEFAULT_VIEW, Z: z, curve: 1 };
        const result = zoomStepView(start, true, z > 1 ? -1 : 1);
        assert.equal(result.Z, 1); assert.deepEqual(result, { ...start, Z: 1 });
    }
    for (const [vr, value, dir] of [[false, 14, 1], [true, 1.5, 1], [true, 0.7, -1]]) {
        const start = { ...DEFAULT_VIEW, [vr ? 'Z' : 'W']: value };
        assert.deepEqual(zoomStepView(start, vr, dir), start);
    }
});
