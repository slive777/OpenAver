// TASK-224b-T8：牆版面 INV-A1／尺寸／命中／UV。
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { placeInFront } from '../vr/vr-player.js';
import { focalCellObjectPosition } from '../focal.js';
import {
    Euler, Quaternion, Vector3, Group, Mesh, PlaneGeometry, Matrix4,
    BufferGeometry, BufferAttribute,
} from '../../../vendor/three/three.module.js';

const {
    WALL_DIST_M, STILLS_DIST_M, WALL_BOTTOM_DEG, POSTER_RATIO, STILLS_MAX,
    layoutWall, cardPlane, containScale, wallPose, hitWall, posterUvWindow, boardGridGeometry,
} = await import('../vr/vr-wall-layout.js');

const BOARD_EXPAND_DEG = 0.8;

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

/** F8：以 cardPlane 平面內 box 建 mesh（Group＋本地矩形）。 */
function addCardBoxMesh(parent, card, sizeDistM) {
    const plane = cardPlane(card, sizeDistM);
    const g = new Group();
    g.rotation.order = plane.pose.order;
    g.position.copy(plane.pose.position);
    g.rotation.set(plane.pose.rotation.x, plane.pose.rotation.y, plane.pose.rotation.z);
    const mesh = new Mesh(new PlaneGeometry(plane.box.w, plane.box.h));
    mesh.position.set(plane.box.x, plane.box.y, 0);
    g.add(mesh);
    parent.add(g);
    return mesh;
}

function addBoardMesh(parent, board, distM) {
    const grid = boardGridGeometry(board, distM, { expandDeg: BOARD_EXPAND_DEG });
    const geo = new BufferGeometry();
    geo.setAttribute('position', new BufferAttribute(grid.positions, 3));
    geo.setIndex(new BufferAttribute(grid.indices, 1));
    const mesh = new Mesh(geo);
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
    const cardMeshes = layout.cards.map((c) => addCardBoxMesh(root, c, layout.distM));
    const boardMesh = addBoardMesh(root, layout.board, layout.distM);
    const meshes = [...cardMeshes, boardMesh];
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

    const boardR = angularRange([boardMesh], yaw, pitch);
    assert.ok(Math.abs(boardR.elMin - (WALL_BOTTOM_DEG - BOARD_EXPAND_DEG)) <= 0.2,
        `${kind} board bottomEl=${boardR.elMin}`);
    // layout `box` 下緣（平板 mesh 受 Rx 弦長影響會略高於設計角）
    const boxBottom = Math.min(...layout.cards.map((c) => c.box.elMin));
    assert.ok(Math.abs(boxBottom - WALL_BOTTOM_DEG) <= 0.2, `${kind} box bottomEl=${boxBottom}`);

    const n = new Vector3(), p = new Vector3(), wq = new Quaternion();
    for (let i = 0; i < layout.cards.length; i++) {
        cardMeshes[i].getWorldPosition(p);
        cardMeshes[i].getWorldQuaternion(wq);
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

/** F4：滿牆時同排方位／上下仰角區間不重疊（cardPlane 等比平面）。 */
test('F4_no_card_overlap_on_cylinder：滿牆同排／上下排不重疊', () => {
    const yaw = 0, pitch = 0;
    for (const [kind, n] of [['vr', 12], ['flat', 12], ['stills', 18]]) {
        const layout = layoutWall(kind, n);
        const root = new Group();
        root.rotation.order = 'YXZ';
        const boxMeshes = layout.cards.map((c) => addCardBoxMesh(root, c, layout.distM));
        const wp = wallPose({ head: HEAD, yaw, pitch });
        root.position.copy(wp.position);
        root.rotation.set(wp.rotation.x, wp.rotation.y, wp.rotation.z);
        root.updateWorldMatrix(true, true);
        const ranges = boxMeshes.map((m) => angularRange([m], yaw, pitch));
        const byRow = new Map();
        for (let i = 0; i < layout.cards.length; i++) {
            const row = layout.cards[i].row;
            if (!byRow.has(row)) byRow.set(row, []);
            byRow.get(row).push({ col: layout.cards[i].col, r: ranges[i] });
        }
        for (const [, rowCards] of byRow) {
            rowCards.sort((a, b) => a.col - b.col);
            for (let k = 0; k < rowCards.length - 1; k++) {
                const a = rowCards[k].r, b = rowCards[k + 1].r;
                assert.ok(a.azMax <= b.azMin + 1e-6 || b.azMax <= a.azMin + 1e-6,
                    `${kind} row overlap az ${JSON.stringify(a)} ${JSON.stringify(b)}`);
            }
        }
        const rows = [...byRow.keys()].sort((a, b) => a - b);
        for (let k = 0; k < rows.length - 1; k++) {
            const upper = byRow.get(rows[k]).map((x) => x.r);
            const lower = byRow.get(rows[k + 1]).map((x) => x.r);
            const uMin = Math.min(...upper.map((r) => r.elMin));
            const lMax = Math.max(...lower.map((r) => r.elMax));
            assert.ok(lMax <= uMin + 1e-6, `${kind} row ${rows[k]}/${rows[k + 1]} el overlap`);
        }
    }
});

/** F5：彎曲底板角度範圍包住所有卡片 box（含標籤）。 */
test('F5_board_covers_cards：底板包住卡片角度範圍', () => {
    const yaw = 0, pitch = 0;
    for (const [kind, n] of [['vr', 12], ['flat', 12], ['stills', 18]]) {
        const layout = layoutWall(kind, n);
        const root = new Group();
        root.rotation.order = 'YXZ';
        const cardMeshes = layout.cards.map((c) => addCardBoxMesh(root, c, layout.distM));
        const boardMesh = addBoardMesh(root, layout.board, layout.distM);
        const wp = wallPose({ head: HEAD, yaw, pitch });
        root.position.copy(wp.position);
        root.rotation.set(wp.rotation.x, wp.rotation.y, wp.rotation.z);
        root.updateWorldMatrix(true, true);
        const cardsR = angularRange(cardMeshes, yaw, pitch);
        const boardR = angularRange([boardMesh], yaw, pitch);
        assert.ok(boardR.azMin <= cardsR.azMin + 1e-6 && boardR.azMax >= cardsR.azMax - 1e-6, `${kind} az`);
        assert.ok(boardR.elMin <= cardsR.elMin + 1e-6 && boardR.elMax >= cardsR.elMax - 1e-6, `${kind} el`);
    }
});

/** F8：同一卡等比；星相對 image 固定；上排 k ＜ 下排。 */
test('F8_cardPlane_uniform_k：等比、星位、上排 k 較小', () => {
    const layout = layoutWall('vr', 12);
    const top = layout.cards.find((c) => c.row === 0);
    const bot = layout.cards.find((c) => c.row === layout.rows - 1);
    assert.ok(top && bot && top.label && bot.label);

    function unscaledRatio(rect) {
        const w = 2 * Math.tan((rect.azMax - rect.azMin) * Math.PI / 360);
        const h = 2 * Math.tan((rect.elMax - rect.elMin) * Math.PI / 360);
        return w / h;
    }
    for (const c of [top, bot]) {
        const p = cardPlane(c, layout.distM);
        for (const key of ['box', 'image', 'label']) {
            const r = p[key];
            assert.ok(r, `${c.id} ${key}`);
            assert.ok(Math.abs(r.w / r.h - unscaledRatio(c[key])) < 1e-9,
                `${c.id} ${key} not proportional: ${r.w / r.h} vs ${unscaledRatio(c[key])}`);
        }
    }
    const pTop = cardPlane(top, layout.distM);
    const pBot = cardPlane(bot, layout.distM);
    assert.ok(pTop.k < pBot.k, `top k=${pTop.k} bot k=${pBot.k}`);
    assert.ok(pTop.star && pBot.star);
    const norm = (p) => ({
        x: (p.star.x - p.image.x) / p.image.w,
        y: (p.star.y - p.image.y) / p.image.h,
    });
    const nt = norm(pTop), nb = norm(pBot);
    assert.ok(Math.abs(nt.x - nb.x) < 1e-9 && Math.abs(nt.y - nb.y) < 1e-9,
        `star rel ${JSON.stringify(nt)} vs ${JSON.stringify(nb)}`);
});

/** F9：containScale 純函式。 */
test('F9_containScale：等比縮進槽', () => {
    const a = containScale(800 / 500, 4 / 3);
    assert.ok(Math.abs(a.x - 1) < 1e-12 && Math.abs(a.y - (4 / 3) / 1.6) < 1e-12, JSON.stringify(a));
    const b = containScale(562 / 800, 3 / 2);
    assert.ok(Math.abs(b.x - (562 / 800) / 1.5) < 1e-12 && Math.abs(b.y - 1) < 1e-12, JSON.stringify(b));
    const c = containScale(800 / 534, 3 / 2);
    assert.ok(Math.abs(c.x - (800 / 534) / 1.5) < 1e-12 && Math.abs(c.y - 1) < 1e-12, JSON.stringify(c));
    assert.deepEqual(containScale(0, 1.5), { x: 1, y: 1 });
    assert.deepEqual(containScale(1.5, NaN), { x: 1, y: 1 });
});
