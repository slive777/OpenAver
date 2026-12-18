// TASK-224b-T8：牆版面 INV-A1／尺寸／命中／UV。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { placeInFront } from '../vr/vr-player.js';
import { focalCellObjectPosition } from '../focal.js';
import {
    Euler, Quaternion, Vector3, Group, Mesh, PlaneGeometry, Matrix4,
} from '../../../vendor/three/three.module.js';

const {
    WALL_DIST_M, STILLS_DIST_M, WALL_BOTTOM_DEG, POSTER_RATIO, STILLS_MAX,
    layoutWall, cardPose, wallPose, hitWall, posterUvWindow,
} = await import('../vr/vr-wall-layout.js');

function expectedFocalOffset(video, imgAspect, ratio) {
    const rx = ratio / imgAspect;
    const s = focalCellObjectPosition(video, imgAspect, ratio);
    if (typeof s !== 'string') return 1 - rx;
    const p = Number(/^([\d.]+)%/.exec(s)?.[1]);
    return Number.isFinite(p) ? (p / 100) * (1 - rx) : 1 - rx;
}

const DROP = 25 * Math.PI / 180;
const HEAD = { x: 0.4, y: 1.5, z: -0.2 };
const TRAY_H = 1.0 * 320 / 1088;

/** 反轉 anchor 旋轉後把世界頂點換成 (az°, el°)；不用旋轉後 AABB。 */
function angularRange(meshes, yaw, pitch) {
    const inv = new Matrix4().makeRotationFromEuler(new Euler(pitch, yaw, 0, 'YXZ')).invert();
    const v = new Vector3();
    let azMin = Infinity, azMax = -Infinity, elMin = Infinity, elMax = -Infinity;
    for (const mesh of meshes) {
        mesh.updateWorldMatrix(true, false);
        const pos = mesh.geometry.attributes.position;
        for (let i = 0; i < pos.count; i++) {
            v.fromBufferAttribute(pos, i);
            mesh.localToWorld(v);
            v.sub(HEAD).applyMatrix4(inv);
            const az = Math.atan2(-v.x, -v.z) * 180 / Math.PI;
            const el = Math.atan2(v.y, Math.hypot(v.x, v.z)) * 180 / Math.PI;
            if (az < azMin) azMin = az;
            if (az > azMax) azMax = az;
            if (el < elMin) elMin = el;
            if (el > elMax) elMax = el;
        }
    }
    return { azMin, azMax, elMin, elMax };
}

function addPoseMesh(parent, rect, distM) {
    const pose = cardPose(rect, distM);
    const mesh = new Mesh(new PlaneGeometry(pose.widthM, pose.heightM));
    mesh.position.copy(pose.position);
    mesh.rotation.order = pose.order;
    mesh.rotation.set(pose.rotation.x, pose.rotation.y, pose.rotation.z);
    parent.add(mesh);
    return mesh;
}

function assertNoOverlap(kind, count, yawIn, pitchIn) {
    const q = new Quaternion().setFromEuler(new Euler(pitchIn, yawIn, 0, 'YXZ'));
    const placed = placeInFront(HEAD, q, { drop: DROP, dist: 1 });
    const { yaw, pitch } = placed;
    const layout = layoutWall(kind, count);
    assert.ok(layout.cards.length > 0, `${kind}/${count}`);
    const root = new Group();
    root.rotation.order = 'YXZ';
    const meshes = layout.cards.map((c) => addPoseMesh(root, c.box, layout.distM));
    const boardMesh = addPoseMesh(root, layout.board, layout.distM);
    meshes.push(boardMesh);
    const pose = wallPose({ head: HEAD, yaw, pitch });
    root.position.copy(pose.position);
    root.rotation.set(pose.rotation.x, pose.rotation.y, pose.rotation.z);
    root.updateWorldMatrix(true, true);

    const tray = new Mesh(new PlaneGeometry(1.0, TRAY_H));
    tray.position.copy(placed.position);
    tray.lookAt(HEAD.x, HEAD.y, HEAD.z);
    tray.updateWorldMatrix(true, true);

    const wallR = angularRange(meshes, yaw, pitch);
    const trayR = angularRange([tray], yaw, pitch);
    const overlap = wallR.azMin < trayR.azMax && wallR.azMax > trayR.azMin
        && wallR.elMin < trayR.elMax && wallR.elMax > trayR.elMin;
    assert.equal(overlap, false, `${kind} n=${count} yaw=${yaw} pitch=${pitch} wall=${JSON.stringify(wallR)} tray=${JSON.stringify(trayR)}`);

    const mid = new Vector3(0, -boardMesh.geometry.parameters.height / 2, 0);
    boardMesh.localToWorld(mid);
    const inv = new Matrix4().makeRotationFromEuler(new Euler(pitch, yaw, 0, 'YXZ')).invert();
    mid.sub(HEAD).applyMatrix4(inv);
    const bottomEl = Math.atan2(mid.y, Math.hypot(mid.x, mid.z)) * 180 / Math.PI;
    assert.ok(Math.abs(bottomEl - WALL_BOTTOM_DEG) <= 0.2, `${kind} bottomEl=${bottomEl}`);

    const n = new Vector3(), p = new Vector3(), wq = new Quaternion();
    for (let i = 0; i < layout.cards.length; i++) {
        meshes[i].getWorldPosition(p);
        meshes[i].getWorldQuaternion(wq);
        n.set(0, 0, 1).applyQuaternion(wq).normalize();
        assert.ok(n.dot(new Vector3().subVectors(HEAD, p).normalize()) >= 0.999, layout.cards[i].id);
    }
}

test('wall_never_overlaps_tray：低頭／轉身開牆不壓托盤（INV-A1）', () => {
    const cases = [
        { yaw: 0.8, pitch: 0.35 }, { yaw: -0.6, pitch: -0.4 },
        { yaw: 1.1, pitch: 0.25 }, { yaw: -0.9, pitch: -0.2 },
    ];
    for (const kind of ['vr', 'flat', 'stills']) {
        for (const count of [kind === 'stills' ? 18 : 12, 5]) {
            for (const { yaw, pitch } of cases) assertNoOverlap(kind, count, yaw, pitch);
        }
    }
});

test('wall_dimensions_and_counts：張數、整牆尺寸、命中、UV', () => {
    const vr = layoutWall('vr', 12);
    assert.equal(vr.cols, 4);
    assert.equal(vr.rows, 3);
    assert.equal(vr.cards.length, 12);
    assert.equal(vr.distM, WALL_DIST_M);
    assert.ok(Math.abs((vr.board.azMax - vr.board.azMin) - 59.0) <= 0.2);
    assert.ok(Math.abs((vr.board.elMax - vr.board.elMin) - 42.1) <= 0.2);
    assert.ok(Math.abs(vr.board.elMin - WALL_BOTTOM_DEG) <= 0.2);
    assert.equal(vr.cards[0].id, 'sim:0');

    const flat = layoutWall('flat', 12);
    assert.equal(flat.cols, 6);
    assert.equal(flat.rows, 2);
    assert.ok(Math.abs((flat.board.azMax - flat.board.azMin) - 67.0) <= 0.2);
    assert.ok(Math.abs((flat.board.elMax - flat.board.elMin) - 36.4) <= 0.2);

    const stills = layoutWall('stills', 18);
    assert.equal(stills.cols, 6);
    assert.equal(stills.rows, 3);
    assert.equal(stills.distM, STILLS_DIST_M);
    const span = Math.max(...stills.cards.map((c) => c.box.azMax)) - Math.min(...stills.cards.map((c) => c.box.azMin));
    assert.ok(Math.abs(span - 160.0) <= 0.5, `stills span ${span}`);
    assert.ok(Math.abs((stills.cards[0].box.azMax - stills.cards[0].box.azMin) - 26) <= 0.2);
    assert.equal(stills.cards[0].label, null);
    assert.equal(stills.cards[0].id, 'still');
    assert.equal(layoutWall('stills', 19).cards.length, STILLS_MAX);

    const two = layoutWall('vr', 2);
    assert.equal(two.cols, 2);
    const m0 = (two.cards[0].box.azMin + two.cards[0].box.azMax) / 2;
    const m1 = (two.cards[1].box.azMin + two.cards[1].box.azMax) / 2;
    assert.ok(Math.abs(m0 + m1) <= 0.2, `2-card centers ${m0},${m1}`);
    const five = layoutWall('vr', 5);
    assert.equal(five.cols, 4);
    assert.equal(five.rows, 2);
    assert.equal(five.cards[4].col, 0);
    assert.deepEqual(layoutWall('vr', 0).board, { azMin: 0, azMax: 0, elMin: 0, elMax: 0 });

    const c0 = vr.cards[0];
    assert.equal(hitWall(vr, (c0.box.azMin + c0.box.azMax) / 2, (c0.box.elMin + c0.box.elMax) / 2), 'sim:0');
    assert.equal(hitWall(vr, c0.box.azMin - 0.3, (vr.board.elMin + vr.board.elMax) / 2), 'wall');
    assert.equal(hitWall(vr, vr.board.azMax + 5, 0), null);

    assert.deepEqual(posterUvWindow('vr', 1.487, null), { repeat: { x: 1, y: 1 }, offset: { x: 0, y: 0 } });
    const aspect = 1.487;
    const rx = POSTER_RATIO / aspect;
    for (const video of [
        null,
        { crop_mode: 'default' },
        { crop_mode: 'auto', auto_focal: '0.80,0.50' },
    ]) {
        const uv = posterUvWindow('flat', aspect, video, POSTER_RATIO);
        assert.ok(Math.abs(uv.repeat.x - rx) < 1e-12);
        assert.ok(Math.abs(uv.offset.x - (1 - uv.repeat.x)) < 1e-12, JSON.stringify({ video, uv }));
    }
    const manual = { crop_mode: 'manual', auto_focal: '0.30,0.50' };
    const withFocal = posterUvWindow('flat', aspect, manual, POSTER_RATIO);
    assert.ok(Math.abs(withFocal.offset.x - expectedFocalOffset(manual, aspect, POSTER_RATIO)) < 1e-12);
    const tall = posterUvWindow('flat', 0.5, null, POSTER_RATIO);
    assert.equal(tall.repeat.x, 1);
    assert.ok(tall.repeat.y < 1 && tall.offset.y + tall.repeat.y <= 1 + 1e-9);
});
