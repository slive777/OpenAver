// TASK-225b-T4：CC 鈕模式、分派、清單列、選取、幾何、互斥與指標。
import test from 'node:test';
import assert from 'node:assert/strict';
import * as three from '../../../vendor/three/three.module.js';
import {
    CC_MENU, ccMode, buildCcRows, ccRowIndex, createCcMenu,
} from '../vr/vr-cc-menu.js';
import { layoutTray, TRAY_CANVAS, TRAY_WIDTH_M } from '../vr/vr-tray-layout.js';
import { createActions } from '../vr/vr-actions.js';
import { createPointers } from '../vr/vr-pointer.js';

const measureText = (s, px) => s.length * px * 0.6;
const LABELS = {
    center: 'C', swap: 'S', curve: 'V', proj180: '180', exit: 'X',
    star: 'Star', stills: 'Stills', similar: 'Sim', cc: 'CC', help: '', number: '',
};
const TRAY_H = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;

function makeCanvas() {
    const ctx = new Proxy({ font: '', fillStyle: '', strokeStyle: '' }, {
        get(target, key) {
            if (key === 'measureText') return (s) => ({ width: String(s).length * 10 });
            if (key in target) return target[key];
            return () => {};
        },
        set(target, key, value) { target[key] = value; return true; },
    });
    return { width: 0, height: 0, getContext: () => ctx };
}

class FakePath2D {}

function makeMenuFixture(opts = {}) {
    const scene = new three.Scene();
    const trayMesh = new three.Mesh(
        new three.PlaneGeometry(TRAY_WIDTH_M, TRAY_H), new three.MeshBasicMaterial(),
    );
    trayMesh.position.set(1.2, 0.5, -0.8);
    trayMesh.rotation.set(0.5, 1.0, 0);
    scene.add(trayMesh);
    trayMesh.updateMatrixWorld(true);

    let st = opts.state ?? { count: 2, on: true, label: '.cht', labels: ['.cht', '.eng'] };
    let rev = 1;
    let ccBtn = opts.ccBtn ?? { x: 700, y: 112, w: 80, h: 100 };
    let uploads = 0;
    const calls = { select: [], off: 0, closeWalls: 0, cancelSimilar: 0 };
    const menu = createCcMenu({
        three, trayMesh, makeCanvas, Path2D: FakePath2D,
        uploader: { upload() { uploads += 1; } },
        layout: () => ({ size: TRAY_CANVAS, buttons: ccBtn ? [{ id: 'cc', ...ccBtn }] : [] }),
        getState: () => st,
        revision: () => rev,
        select: (l) => calls.select.push(l),
        off: () => { calls.off += 1; },
        closeWalls: () => { calls.closeWalls += 1; },
        cancelSimilar: () => { calls.cancelSimilar += 1; },
        texts: { off: '關閉', more: (n) => `還有 ${n} 個` },
    });
    return {
        scene, trayMesh, menu, calls,
        uploads: () => uploads,
        setState: (s) => { st = s; },
        bumpRev: () => { rev += 1; },
        setCcBtn: (b) => { ccBtn = b; },
    };
}

function aim(c, p) {
    c.updateMatrixWorld(true);
    c.quaternion.setFromUnitVectors(
        new three.Vector3(0, 0, -1),
        p.clone().sub(new three.Vector3().setFromMatrixPosition(c.matrixWorld)).normalize(),
    );
    c.updateMatrixWorld(true);
}

test('225b-T4-C1 cc button mode and dispatch', () => {
    assert.equal(ccMode(0), 'none');
    assert.equal(ccMode(1), 'toggle');
    assert.equal(ccMode(2), 'menu');
    assert.equal(ccMode(7), 'menu');

    const off = layoutTray({ vr: true, partCount: 1, labels: LABELS, measureText, features: { similar: true, cc: false } });
    assert.equal(off.buttons.some((b) => b.id === 'cc'), false);
    const on = layoutTray({ vr: true, partCount: 1, labels: LABELS, measureText, features: { similar: true, cc: true } });
    const ids = on.buttons.map((b) => b.id);
    assert.equal(ids.indexOf('cc'), ids.indexOf('similar') + 1);

    const log = [];
    const actions = createActions({ cc: () => log.push('cc'), ccPick: (x) => log.push(x) });
    assert.equal(actions.run('cc'), true);
    assert.equal(actions.run('cc:off'), true);
    assert.equal(actions.run('cc:3'), true);
    assert.equal(actions.run('cc:x'), false);
    assert.deepEqual(log, ['cc', 'off', 3]);
});

test('225b-T4-C3 menu rows and selection', () => {
    const offRows = buildCcRows({ labels: ['.cht', '.eng'], on: false, label: null, offText: '關閉', more: (n) => `還有 ${n} 個` });
    assert.deepEqual(offRows.map((r) => [r.id, r.checked]), [['cc:off', true], ['cc:0', false], ['cc:1', false]]);
    const seven = ['.a', '.b', '.c', '.d', '.e', '.f', '.g'];
    const sevenRows = buildCcRows({ labels: seven, on: true, label: '.c', offText: '關閉', more: (n) => `還有 ${n} 個` });
    assert.equal(sevenRows.length, 8);
    assert.equal(sevenRows[3].id, 'cc:2');
    assert.equal(sevenRows[3].checked, true);
    assert.equal(sevenRows[7].id, null);
    assert.equal(sevenRows[7].text, '還有 1 個');

    const h = 3 * CC_MENU.rowM + 2 * CC_MENU.padM;
    assert.equal(ccRowIndex(3, 1 - (CC_MENU.padM * 0.5) / h), -1);
    assert.equal(ccRowIndex(3, 1 - (CC_MENU.padM + CC_MENU.rowM * 0.5) / h), 0);
    assert.equal(ccRowIndex(3, 1 - (CC_MENU.padM + CC_MENU.rowM * 2.5) / h), 2);
    assert.equal(ccRowIndex(3, (CC_MENU.padM * 0.5) / h), -1);

    const fx = makeMenuFixture({ ccBtn: { x: 904, y: 112, w: 80, h: 100 } });
    fx.menu.open();
    const panel = fx.menu.targets()[0].mesh;
    panel.updateWorldMatrix(true, false);
    const localCenter = fx.trayMesh.worldToLocal(panel.getWorldPosition(new three.Vector3()));
    const expectedH = 3 * CC_MENU.rowM + 2 * CC_MENU.padM;
    assert.ok(Math.abs(localCenter.x - (0.5 - CC_MENU.widthM / 2)) < 1e-4);
    assert.ok(Math.abs((localCenter.y - expectedH / 2) - (TRAY_H / 2 + CC_MENU.gapM)) < 1e-4);

    fx.menu.pick(1);
    assert.deepEqual(fx.calls.select, ['.eng']);
    assert.equal(fx.menu.isOpen(), false);
    fx.menu.open();
    fx.menu.pick('off');
    assert.equal(fx.calls.off, 1);
    assert.equal(fx.menu.isOpen(), false);
    fx.menu.open();
    fx.menu.pick(99);
    assert.equal(fx.calls.select.length, 1);
    assert.equal(fx.menu.isOpen(), false);
    fx.menu.dispose();
});

test('225b-T4-C4 menu exclusion and pointing', () => {
    const fx = makeMenuFixture();
    fx.menu.open();
    assert.equal(fx.calls.closeWalls, 1);
    assert.equal(fx.calls.cancelSimilar, 1);
    assert.equal(fx.menu.state().visible, true);
    assert.equal(fx.menu.targets().length, 1);
    assert.equal(fx.uploads(), 1);
    fx.menu.open();
    assert.equal(fx.calls.closeWalls, 1);
    assert.equal(fx.calls.cancelSimilar, 1);
    fx.menu.frame({ trayVisible: true });
    assert.equal(fx.uploads(), 1);

    const ptr = createPointers({
        three, scene: fx.scene, mesh: fx.trayMesh,
        isOpen: () => true, hitId: () => null, layout: () => null,
        targets: () => (fx.menu.isOpen() ? fx.menu.targets() : []),
    });
    const panel = fx.menu.targets()[0].mesh;
    panel.updateWorldMatrix(true, false);
    const c0 = new three.Group();
    const front = panel.localToWorld(new three.Vector3(0, 0, 1));
    c0.position.copy(front);
    fx.scene.add(c0);
    ptr.add(c0);
    const p0 = fx.menu.pointOf('cc:0');
    aim(c0, new three.Vector3(p0.x, p0.y, p0.z));
    ptr.frame([true, false]);
    assert.equal(ptr.pointing(), true);
    assert.equal(ptr.hovered(), 'cc:0');

    const padLocal = new three.Vector3(0, (3 * CC_MENU.rowM + 2 * CC_MENU.padM) / 2 - CC_MENU.padM * 0.5, 0);
    const padWorld = panel.localToWorld(padLocal);
    aim(c0, padWorld);
    ptr.frame([true, false]);
    assert.equal(ptr.pointing(), true);
    assert.equal(ptr.hovered(), 'tray');

    fx.menu.frame({ trayVisible: false });
    assert.equal(fx.menu.isOpen(), false);
    assert.equal(fx.menu.targets().length, 0);

    // 列數改變換新貼圖
    fx.menu.open();
    const tex1 = fx.menu.targets()[0].mesh.material.map;
    fx.menu.close();
    fx.setState({ count: 3, on: false, label: null, labels: ['.a', '.b', '.c'] });
    fx.menu.open();
    const tex2 = fx.menu.targets()[0].mesh.material.map;
    assert.notEqual(tex2, tex1);
    fx.setCcBtn(null);
    fx.menu.frame({ trayVisible: true });
    assert.equal(fx.menu.isOpen(), false);
    fx.menu.dispose();
    fx.menu.close();
    fx.menu.frame({ trayVisible: false });
});
