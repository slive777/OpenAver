// TASK-224a-T8a：只畫正在用的那支；托盤關不畫；命中距離與 hover。
import test from 'node:test';
import assert from 'node:assert/strict';
import * as three from '../../../vendor/three/three.module.js';
import {
    createPointers, padActive, LINE_RENDER_ORDER, DOT_RENDER_ORDER, MISS_LEN_M,
} from '../vr/vr-pointer.js';

function yaw(c, deg) {
    c.quaternion.setFromAxisAngle(new three.Vector3(0, 1, 0), (deg * Math.PI) / 180);
    c.updateMatrixWorld(true);
}

test('T8a-pointer-active-only', () => {
    assert.equal(padActive({ axes: [0, 0, 0.35, 0], buttons: [] }), false);
    assert.equal(padActive({ axes: [0, 0, 0.7, 0], buttons: [] }), true);
    assert.equal(padActive({ axes: [0, 0, 0, 0.4], buttons: [] }), true);
    const scene = new three.Scene();
    const mesh = new three.Mesh(
        new three.PlaneGeometry(1.3, 0.3516), new three.MeshBasicMaterial(),
    );
    mesh.position.z = -1; scene.add(mesh); mesh.updateMatrixWorld(true);
    let open = false;
    const ptr = createPointers({
        three, scene, mesh, isOpen: () => open, hitId: () => 'play', layout: () => null,
    });
    const c0 = new three.Group(), c1 = new three.Group();
    scene.add(c0); scene.add(c1); ptr.add(c0); ptr.add(c1);
    c0.updateMatrixWorld(true); c1.updateMatrixWorld(true);
    assert.equal(ptr.frame([false, false]), null);
    assert.deepEqual(ptr.state().map((p) => p.drawLine), [false, false]);
    open = true;
    assert.equal(ptr.frame([false, false]), null);
    assert.deepEqual(ptr.state().map((p) => [p.drawLine, p.drawDot]), [[false, false], [false, false]]);
    yaw(c0, 2);
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.pointing(), true);
    let st = ptr.state();
    assert.equal(st[0].drawLine, true); assert.equal(st[1].drawLine, false);
    const line0 = c0.children[0];
    assert.ok(Math.abs(line0.scale.z - 1) < 0.05);
    assert.equal(st[0].drawDot, true);
    assert.equal(line0.renderOrder, LINE_RENDER_ORDER);
    assert.equal(line0.material.depthTest, false);
    const dot = scene.children.find((o) => o.geometry?.type === 'SphereGeometry');
    assert.equal(dot.renderOrder, DOT_RENDER_ORDER);
    assert.equal(dot.material.depthTest, false);
    yaw(c0, 90);
    assert.equal(ptr.frame([false, false]), null);
    // BR1：正在用的 c0 已指開 → pointing false（另一支未用即使指著托盤也不算）
    assert.equal(ptr.pointing(), false);
    st = ptr.state();
    assert.equal(st[0].drawLine, true); assert.equal(st[0].drawDot, false);
    assert.equal(line0.scale.z, MISS_LEN_M);
    yaw(c1, 2);
    ptr.frame([false, false]);
    assert.deepEqual(ptr.state().map((p) => p.drawLine), [false, true]);
    open = false;
    ptr.frame([false, false]);
    assert.deepEqual(ptr.state().map((p) => p.drawLine || p.drawDot), [false, false]);
});

test('BR1-pointing-active-only', () => {
    const scene = new three.Scene();
    const mesh = new three.Mesh(
        new three.PlaneGeometry(1.3, 0.3516), new three.MeshBasicMaterial(),
    );
    mesh.position.z = -1; scene.add(mesh); mesh.updateMatrixWorld(true);
    let open = true;
    const ptr = createPointers({
        three, scene, mesh, isOpen: () => open, hitId: () => 'play', layout: () => null,
    });
    const c0 = new three.Group(), c1 = new three.Group();
    scene.add(c0); scene.add(c1); ptr.add(c0); ptr.add(c1);
    c0.updateMatrixWorld(true); c1.updateMatrixWorld(true);

    // 從沒動過：即使姿態對準托盤也不算指著
    assert.equal(ptr.frame([false, false]), null);
    assert.equal(ptr.pointing(), false);

    // 用過的那支指著 → true
    yaw(c0, 2);
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.pointing(), true);

    // (a) c0 正指著托盤時，c1 只晃動 5° 不能搶；帶 input 才能搶
    yaw(c1, 5);
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.active(), 0);
    assert.equal(ptr.frame([false, true]), 'play');
    assert.equal(ptr.active(), 1);

    // 回到 c0 指著：先讓 c1 姿態安定，再用 input 把 current 還給 c0
    yaw(c1, 0);
    ptr.frame([false, false]);
    assert.equal(ptr.active(), 1);
    ptr.frame([true, false]);
    assert.equal(ptr.active(), 0);
    assert.equal(ptr.pointing(), true);

    // (b) c0 沒指著托盤時，c1 晃動 → 照舊換成 c1
    yaw(c0, 90);
    assert.equal(ptr.frame([false, false]), null);
    assert.equal(ptr.pointing(), false);
    yaw(c1, 7);
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.active(), 1);

    // 換成 c0 指著再測 (c)：先安定 c1 再 input 還給 c0
    yaw(c1, 0);
    ptr.frame([false, false]);
    yaw(c0, 2);
    ptr.frame([true, false]);
    assert.equal(ptr.active(), 0);
    assert.equal(ptr.pointing(), true);

    // (c) c0 指著、失去追蹤後 c1 晃動 → 可換
    c0.visible = false;
    yaw(c1, 12);
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.active(), 1);

    // BR2：用過的手把指著 → 失去追蹤 → 不算 pointed、無 hover、無線無點；恢復後回來
    c1.visible = false;
    assert.equal(ptr.frame([false, false]), null);
    assert.equal(ptr.pointing(), false);
    assert.deepEqual(ptr.state().map((p) => p.drawLine || p.drawDot), [false, false]);
    c1.visible = true;
    assert.equal(ptr.frame([false, false]), 'play');
    assert.equal(ptr.pointing(), true);

    // 還給 c0 指著，準備 (d)：閒置手把失去追蹤後換姿再回來
    yaw(c1, 0);
    ptr.frame([false, false]);
    yaw(c0, 2);
    c0.visible = true;
    ptr.frame([true, false]);
    assert.equal(ptr.active(), 0);
    assert.equal(ptr.pointing(), true);

    // (d) 閒置 c1 失去追蹤；c0 先轉開使 hold=false；c1 換姿再回來（靜止）→ 不成為 active
    c1.visible = false;
    ptr.frame([false, false]);
    yaw(c0, 90);
    ptr.frame([false, false]);
    assert.equal(ptr.active(), 0);
    assert.equal(ptr.pointing(), false);
    yaw(c1, 25);
    c1.visible = true;
    assert.equal(ptr.frame([false, false]), null);
    assert.equal(ptr.active(), 0);
});
