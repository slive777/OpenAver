// 字幕貼圖、mesh、掛載與上傳閘（three 注入）。
import { configureUiTexture } from './vr-upload.js';
import {
    SUB, blockHeightDeg, sizeM, wrapSentences, pickPlacement, poseFor, createFollow,
} from './vr-subtitle-layout.js';

const rad = d => d * Math.PI / 180;

export function drawSubtitle(ctx, lines, { width, height }) {
    ctx.clearRect(0, 0, width, height);
    const fontPx = SUB.fontDeg * SUB.pxPerDeg;
    const stepPx = SUB.lineStepDeg * SUB.pxPerDeg;
    ctx.font = `${fontPx}px sans-serif`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    ctx.lineWidth = SUB.strokeDeg * SUB.pxPerDeg;
    ctx.strokeStyle = '#000';
    ctx.fillStyle = '#fff';
    const cx = width / 2;
    const bottomY = height - (SUB.bottomPadDeg + SUB.lineStepDeg / 2) * SUB.pxPerDeg;
    const n = lines.length;
    for (let i = 0; i < n; i++) {
        const y = bottomY - (n - 1 - i) * stepPx;
        ctx.strokeText(lines[i], cx, y);
        ctx.fillText(lines[i], cx, y);
    }
}

export function createSubtitleView({ three, scene, stage, trayMesh, makeCanvas, uploader }) {
    const width = Math.round(SUB.maxWidthDeg * SUB.pxPerDeg);
    const height = Math.round(blockHeightDeg(SUB.maxLines) * SUB.pxPerDeg);
    const canvas = makeCanvas();
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    const texture = new three.CanvasTexture(canvas);
    configureUiTexture(texture, three, { mipmaps: false });
    const geometry = new three.PlaneGeometry(1, 1);
    geometry.translate(0, 0.5, 0);
    const material = new three.MeshBasicMaterial({ map: texture, transparent: true, depthTest: false });
    const mesh = new three.Mesh(geometry, material);
    mesh.renderOrder = 7;
    mesh.rotation.order = 'YXZ';
    mesh.visible = false;

    const follow = createFollow();
    const parents = { screen: stage, rig: scene, tray: trayMesh };
    const parentNames = { screen: 'stage', rig: 'scene', tray: 'tray' };
    let parentKey = null;
    let placement = 'hidden';
    let want = null;
    let uploadedCue = null;
    let uploads = 0;
    const measure = text => ctx.measureText(text).width;

    function mount(nextKey) {
        const nextParent = parents[nextKey];
        if (!nextParent || mesh.parent === nextParent) return;
        mesh.parent?.remove(mesh);
        nextParent.add(mesh);
        parentKey = parentNames[nextKey];
    }

    function frame(input) {
        want = input.enabled && input.cue ? input.cue.key : null;
        placement = pickPlacement({
            enabled: input.enabled,
            hasCue: want != null,
            switchIdle: input.switchIdle,
            phase: input.phase,
            wallsOpen: input.wallsOpen,
            ccOpen: input.ccOpen,
            hudMode: input.hudMode,
            trayVisible: input.trayVisible,
            isVr: input.isVr,
        });
        const rig = follow.step({
            trayVisible: input.trayVisible,
            isVr: input.isVr,
            head: input.head,
            trayAnchor: input.trayAnchor,
            now: input.now,
        });
        if (placement === 'rig' && (!input.head || !rig)) placement = 'hidden';
        if (placement !== 'hidden') {
            mount(placement);
            const p = poseFor(placement, {
                isVr: input.isVr, W: input.W, aspect: input.aspect, scale: input.scale,
            });
            const scaleDist = placement === 'tray'
                ? (input.isVr ? SUB.vrDistM : SUB.flatDistM)
                : p.distM;
            mesh.scale.set(
                sizeM(SUB.maxWidthDeg, scaleDist) * p.scale,
                sizeM(blockHeightDeg(SUB.maxLines), scaleDist) * p.scale,
                1,
            );
            if (placement === 'rig') {
                const a = rig.pitch - rad(p.bottomDeg);
                const h = Math.cos(a) * p.distM;
                mesh.position.set(
                    input.head.position.x - Math.sin(rig.yaw) * h,
                    input.head.position.y + Math.sin(a) * p.distM,
                    input.head.position.z - Math.cos(rig.yaw) * h,
                );
                mesh.rotation.set(a, rig.yaw, 0);
            } else if (placement === 'screen') {
                const b = rad(p.bottomDeg);
                mesh.position.set(0, -p.distM * Math.sin(b), -p.distM * Math.cos(b));
                mesh.rotation.set(-b, 0, 0);
            } else {
                mesh.position.set(0, p.localY, 0);
                mesh.rotation.set(0, 0, 0);
            }
        }
        if (want != null && want !== uploadedCue && !input.uploadBlocked) {
            ctx.font = `${SUB.fontDeg * SUB.pxPerDeg}px sans-serif`;
            const strokeW = SUB.strokeDeg * SUB.pxPerDeg;
            const lines = wrapSentences(input.cue.sentences, measure, width - 2 * strokeW, SUB.maxLines);
            drawSubtitle(ctx, lines, { width, height });
            uploader.upload(texture);
            uploadedCue = want;
            uploads += 1;
        }
        mesh.visible = placement !== 'hidden' && want != null && want === uploadedCue;
        return placement;
    }

    function resetCue() {
        uploadedCue = null;
    }

    function state() {
        return { visible: mesh.visible, placement, uploads, want, drawn: uploadedCue };
    }

    function pose() {
        if (!parentKey) return null;
        const wp = mesh.getWorldPosition(new three.Vector3());
        return {
            parent: parentKey,
            visible: mesh.visible,
            position: { x: wp.x, y: wp.y, z: wp.z },
            scaleX: mesh.scale.x,
        };
    }

    function dispose() {
        mesh.parent?.remove(mesh);
        parentKey = null;
        geometry.dispose();
        material.dispose();
        texture.dispose();
    }

    return { frame, resetCue, state, pose, dispose };
}
