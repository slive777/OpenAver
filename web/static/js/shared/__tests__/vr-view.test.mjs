import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Group, Vector3 } from '../../../vendor/three/three.module.js';
import {
    TAP_MOVE_RAD, TILT_LIMIT, ZOOM_RATE, W_MIN, W_MAX, D_FIXED, DEFAULT_VIEW,
    ZOOM_VR_MIN, ZOOM_VR_MAX, ZOOM_VR_RATE, stepZoomVr,
    dirOf, beginDrag, dragMove, stepZoom, nextCurve, normalizeView,
} from '../vr/vr-view.js';
function vec(yaw, pitch) {
    const c = Math.cos(pitch);
    return { x: -Math.sin(yaw) * c, y: Math.sin(pitch), z: -Math.cos(yaw) * c };
}
function fwd(yaw, tilt) {
    const g = new Group();
    g.rotation.order = 'YXZ';
    g.rotation.set(tilt, yaw, 0);
    return new Vector3(0, 0, -1).applyQuaternion(g.quaternion);
}
function move(y0, p0, y1, p1, yaw = 0, tilt = 0) {
    return dragMove(beginDrag(dirOf(vec(y0, p0)), { yaw, tilt }), dirOf(vec(y1, p1)));
}
test('T2-drag-direction：手往右／往上 → 內容往右／往上；0.03 點、0.2 拖', () => {
    assert.equal(TAP_MOVE_RAD, 0.06);
    const r = move(0, 0, -0.2, 0), u = move(0, 0, 0, 0.2);
    assert.ok(fwd(r.yaw, r.tilt).x > 0);
    assert.ok(fwd(u.yaw, u.tilt).y > 0);
    assert.equal(move(0, 0, -0.03, 0).moved, false);
    assert.equal(move(0, 0, -0.2, 0).moved, true);
});
test('T2-drag-pitch-and-wrap：高 pitch 等比例；±π 不跳圈；tilt 夾 ±1.5', () => {
    assert.equal(TILT_LIMIT, 1.5);
    assert.ok(Math.abs(move(0, 1.3, 0, 1.4).tilt - move(0, 0, 0, 0.1).tilt) < 1e-9);
    assert.ok(Math.abs(move(0, 1.3, 0, 1.2).tilt - (-0.1)) < 1e-9);
    assert.equal(move(0, 0, 0, 0.5, 0, 1.4).tilt, TILT_LIMIT);
    assert.equal(move(0, 0, 0, -0.5, 0, -1.4).tilt, -TILT_LIMIT);
    const w = move(3.1, 0, -3.1, 0, 3.1, 0);
    assert.ok(Math.abs(w.yaw - 3.1) < 0.1 && w.yaw - 3.1 > 0);
});
test('T2-zoom-clamp：上下推方向對、夾 14／1.2；舊記憶去 d；彎度循環', () => {
    assert.equal(ZOOM_RATE, 0.9);
    assert.equal(W_MIN, 1.2);
    assert.equal(W_MAX, 14);
    assert.equal(D_FIXED, 3);
    assert.deepEqual(DEFAULT_VIEW, { curve: 2, W: 10 / 3, Z: 1 });
    assert.ok(stepZoom(4, -1, 100) > 4 && stepZoom(4, 1, 100) < 4);
    let up = 10, dn = 2;
    for (let i = 0; i < 80; i++) { up = stepZoom(up, -1, 100); dn = stepZoom(dn, 1, 100); }
    assert.equal(up, W_MAX);
    assert.equal(dn, W_MIN);
    assert.equal(stepZoom(4, -1, 5000), stepZoom(4, -1, 100));
    const n = normalizeView({ curve: 1, W: 5, d: 3 });
    assert.deepEqual(n, { curve: 1, W: 5, Z: 1 });
    assert.deepEqual(Object.keys(n).sort(), ['W', 'Z', 'curve']);
    assert.deepEqual(normalizeView(null), DEFAULT_VIEW);
    assert.deepEqual(normalizeView('x'), DEFAULT_VIEW);
    assert.equal(nextCurve(2), 0);
    assert.equal(nextCurve(0), 1);
    assert.equal(nextCurve(1), 2);
});

test('T5-A：往上推拉近、夾 0.7–1.5、y=0 不變', () => {
    assert.equal(ZOOM_VR_MIN, 0.7);
    assert.equal(ZOOM_VR_MAX, 1.5);
    assert.equal(ZOOM_VR_RATE, 0.35);
    assert.ok(stepZoomVr(1, -1, 100) > 1);
    assert.ok(stepZoomVr(1, 1, 100) < 1);
    assert.equal(stepZoomVr(1.2, 0, 100), 1.2);
    let up = 1, dn = 1;
    for (let i = 0; i < 80; i++) { up = stepZoomVr(up, -1, 100); dn = stepZoomVr(dn, 1, 100); }
    assert.equal(up, ZOOM_VR_MAX);
    assert.equal(dn, ZOOM_VR_MIN);
    assert.equal(stepZoomVr(1, -1, 5000), stepZoomVr(1, -1, 100));
});

test('T5-C：normalizeView 的 Z round-trip／缺值／越界／非有限', () => {
    assert.equal(normalizeView({ curve: 2, W: 3, Z: 1.25 }).Z, 1.25);
    assert.equal(normalizeView({ curve: 2, W: 3 }).Z, 1);
    assert.equal(normalizeView({ curve: 2, W: 3, Z: 2 }).Z, ZOOM_VR_MAX);
    assert.equal(normalizeView({ curve: 2, W: 3, Z: 0.2 }).Z, ZOOM_VR_MIN);
    assert.equal(normalizeView({ curve: 2, W: 3, Z: NaN }).Z, 1);
    assert.equal(normalizeView({ curve: 2, W: 3, Z: Infinity }).Z, 1);
    const a = normalizeView({ curve: 1, W: 4, Z: 1.1 });
    const b = normalizeView(a);
    assert.deepEqual(b, a);
    assert.notEqual(b, a);
    assert.notEqual(normalizeView(null), DEFAULT_VIEW);
});

