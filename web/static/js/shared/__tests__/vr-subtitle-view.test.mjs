import test from 'node:test';
import assert from 'node:assert/strict';
import * as three from '../../../vendor/three/three.module.js';
import { SUB, RIG_BOTTOM_DEG } from '../vr/vr-subtitle-layout.js';
import { TRAY_CANVAS, TRAY_DIST_M, TRAY_WIDTH_M } from '../vr/vr-tray-layout.js';
import { createSubtitleView } from '../vr/vr-subtitle-view.js';

const deg = r => r * 180 / Math.PI;
function makeFakeCanvas() {
    const ctx = {
        font: '', textAlign: '', textBaseline: '', lineJoin: '', lineWidth: 0, strokeStyle: '', fillStyle: '',
        clearRect() {}, fillText() {}, strokeText() {},
        measureText: (s) => ({ width: s.length * 10 }),
    };
    return { width: 0, height: 0, getContext: () => ctx };
}

test('225b-T2-S3 view upload gate and mount', () => {
    const scene = new three.Scene();
    const stage = new three.Group();
    scene.add(stage);
    const trayH = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
    const trayMesh = new three.Mesh(new three.PlaneGeometry(TRAY_WIDTH_M, trayH), new three.MeshBasicMaterial());
    trayMesh.position.set(1.2, 0.5, -0.8);
    trayMesh.rotation.set(0.5, 1.0, 0);
    scene.add(trayMesh);

    let uploads = 0;
    const uploader = { upload() { uploads += 1; } };
    const view = createSubtitleView({ three, scene, stage, trayMesh, makeCanvas: makeFakeCanvas, uploader });
    const headPos = { x: 0.3, y: 1.6, z: -0.2 };
    const head = { position: headPos, yaw: 0.4, pitch: 0.1 };
    const base = {
        now: 0, enabled: true, cue: { key: 'c1', sentences: ['hello'] }, scale: 1,
        isVr: true, switchIdle: true, phase: 'playing', hudMode: null,
        wallsOpen: false, ccOpen: false, trayVisible: false, uploadBlocked: false,
        W: 4, aspect: 9 / 16, head,
    };

    // Frozen first -> 0 uploads, hidden
    view.frame({ ...base, uploadBlocked: true });
    assert.equal(uploads, 0);
    assert.equal(view.state().visible, false);
    // Unfrozen -> 1 upload, visible
    view.frame({ ...base, now: 50 });
    assert.equal(uploads, 1);
    assert.equal(view.state().visible, true);
    // Same cue -> 0 extra uploads
    view.frame({ ...base, now: 100 });
    assert.equal(uploads, 1);
    // Verify rig world angle matches RIG_BOTTOM_DEG
    scene.updateMatrixWorld(true);
    const rigPose = view.pose();
    const headDir = new three.Vector3(0, 0, -1).applyEuler(new three.Euler(head.pitch, head.yaw, 0, 'YXZ'));
    const toSub = new three.Vector3(rigPose.position.x - headPos.x, rigPose.position.y - headPos.y, rigPose.position.z - headPos.z);
    assert.ok(Math.abs(deg(toSub.angleTo(headDir)) - RIG_BOTTOM_DEG) < 1e-4);
    assert.ok(toSub.y < headDir.y * SUB.vrDistM);
    // Same cue hidden -> restored -> 0 uploads
    view.frame({ ...base, now: 150, wallsOpen: true });
    assert.equal(view.state().visible, false);
    view.frame({ ...base, now: 200, wallsOpen: false });
    assert.equal(view.state().visible, true);
    assert.equal(uploads, 1);
    // Mount change rig -> tray -> rig -> 0 uploads, check tray gap & visual height parity
    view.frame({ ...base, now: 250, trayVisible: true });
    assert.equal(uploads, 1);
    scene.updateMatrixWorld(true);
    const trayPose = view.pose();
    assert.equal(trayPose.parent, 'tray');
    const localBottom = trayMesh.worldToLocal(new three.Vector3(trayPose.position.x, trayPose.position.y, trayPose.position.z));
    assert.ok(Math.abs((localBottom.y - trayH / 2) - SUB.trayGapM) < 1e-5);
    assert.ok(Math.abs((trayPose.scaleX / TRAY_DIST_M) - (rigPose.scaleX / SUB.vrDistM)) < 1e-5);
    view.frame({ ...base, now: 300, trayVisible: false });
    assert.equal(uploads, 1);
    assert.equal(view.pose().parent, 'scene');
    // New cue -> 1 upload
    view.frame({ ...base, now: 350, cue: { key: 'c2', sentences: ['world'] } });
    assert.equal(uploads, 2);
    // New cue while frozen -> visible=false, uploads unchanged
    view.frame({ ...base, now: 400, cue: { key: 'c3', sentences: ['frozen'] }, uploadBlocked: true });
    assert.equal(uploads, 2);
    assert.equal(view.state().visible, false);
    // Scale 0.5 and 2.0 on the same view: rig -> tray preserves gap, angle, and visual height
    for (let i = 0; i < 2; i++) {
        const s = i === 0 ? 0.5 : 2.0;
        const t = 500 + i * 100;
        view.frame({ ...base, now: t, scale: s, trayVisible: false });
        scene.updateMatrixWorld(true);
        const rp = view.pose();
        const rs = new three.Vector3(rp.position.x - headPos.x, rp.position.y - headPos.y, rp.position.z - headPos.z);
        assert.ok(Math.abs(deg(rs.angleTo(headDir)) - RIG_BOTTOM_DEG) < 1e-4);
        view.frame({ ...base, now: t + 50, scale: s, trayVisible: true });
        scene.updateMatrixWorld(true);
        const tp = view.pose();
        const lb = trayMesh.worldToLocal(new three.Vector3(tp.position.x, tp.position.y, tp.position.z));
        assert.ok(Math.abs((lb.y - trayH / 2) - SUB.trayGapM) < 1e-5);
        assert.ok(Math.abs((tp.scaleX / TRAY_DIST_M) - (rp.scaleX / SUB.vrDistM)) < 1e-5);
    }
    view.dispose();
});
