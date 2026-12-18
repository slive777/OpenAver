import { detectProjection } from './vr-projection.js';
import { onEnded, step, createAbLoop } from './vr-playlist.js';
import { createInput } from './vr-input.js';
import { createPanel, videoMemoryKey, readMemory, writeMemory } from './vr-panel.js';

let active = null;
const videoUrl = path => `/api/gallery/video?path=${encodeURIComponent(path)}`;

export function placeInFront(position, quaternion, { drop, dist }) {
    const yaw = recenterPose(position, quaternion).yaw;
    const { x, y, z, w } = quaternion;
    const pitch = Math.asin(Math.max(-1, Math.min(1, 2 * (x * w - y * z))));
    const angle = pitch - drop, horizontal = Math.cos(angle) * dist;
    return { position: { x: position.x - Math.sin(yaw) * horizontal, y: position.y + Math.sin(angle) * dist, z: position.z - Math.cos(yaw) * horizontal }, yaw, pitch };
}

export function recenterPose(position, quaternion) {
    const { x, y, z, w } = quaternion;
    const m23 = 2 * (y * z - x * w);
    const pitch = Math.asin(-Math.max(-1, Math.min(1, m23)));
    const yaw = Math.abs(m23) < 0.9999999
        ? Math.atan2(2 * (x * z + y * w), 1 - 2 * (x * x + y * y))
        : Math.atan2(2 * (y * w - x * z), 1 - 2 * (y * y + z * z));
    return { position: { x: position.x, y: position.y, z: position.z }, yaw, tilt: Math.abs(pitch) > 0.35 ? pitch : 0 };
}

export function playInVr({ path, onExit = () => {}, onSummon = () => {} }, deps = {}) {
    if (active) return active;
    const doc = deps.document ?? globalThis.document;
    const nav = deps.navigator ?? globalThis.navigator;
    const fetcher = deps.fetch ?? globalThis.fetch;
    const storage = deps.localStorage ?? globalThis.localStorage;
    const t = deps.t ?? globalThis.window.t;
    const toast = deps.toast ?? ((...args) => globalThis.Alpine.store('toast').show(...args));
    const video = doc.createElement('video');
    video.playsInline = true;
    video.preload = 'auto';
    video.src = videoUrl(path);
    video.setAttribute('data-vr-player', '');
    Object.assign(video.style, {
        position: 'fixed', inset: '0', width: '100%', height: '100%',
        background: 'black', objectFit: 'contain', zIndex: '9999',
    });
    doc.body.appendChild(video);
    const playPromise = video.play();
    let request;
    try { request = nav.xr.requestSession('immersive-vr', { optionalFeatures: ['local-floor', 'hand-tracking'] }); }
    catch (error) { request = Promise.reject(error); }
    const loadThree = deps.loadThree ?? (() => import('/static/vendor/three/three.module.js'));

    let session = null, renderer = null, texture = null, stage = null, scene = null, camera = null, loading = null, loadingTexture = null;
    let meshes = [], stopped = false, phase = 'entering', parts = [{ url: videoUrl(path) }],
        partIndex = 0, keys = [], swap = false, projection = null, three = null;
    let view = { curve: 2, W: 10 / 3, d: 3 };
    let memoryKey = '', panel = null, input = null, panelMesh = null, panelTexture = null, flashMesh = null, flashTexture = null;
    let controllers = [], frameNow = 0, more = false, lastFrame = 0, keyRequest = 0;
    const ab = createAbLoop(() => video.src);
    const state = () => ({ phase, partIndex, partCount: parts.length, swap, projection, keys, panelVisible: panel?.visible() ?? false });
    function remember() {
        if (!memoryKey) return;
        try { storage.setItem(memoryKey, JSON.stringify({ swap, projection })); } catch { /* storage unavailable */ }
    }
    async function get(endpoint, requestPath) {
        try {
            const response = await fetcher(`/api/gallery/video/${endpoint}?path=${encodeURIComponent(requestPath)}`);
            return response.ok ? await response.json() : {};
        } catch { return {}; }
    }
    async function loadKeys(requestPath) {
        const index = partIndex, requestId = ++keyRequest;
        keys = [];
        const data = await get('keyframes', requestPath);
        if (!stopped && partIndex === index && requestId === keyRequest) keys = Array.isArray(data.keys) ? data.keys : [];
    }
    function loadPartKeys() {
        const partPath = new URL(parts[partIndex].url, 'http://localhost').searchParams.get('path') ?? path;
        loadKeys(partPath);
    }
    function clearMeshes() {
        for (const mesh of meshes) { stage.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); }
        meshes = [];
    }
    function build() {
        if (!stage || !texture) return;
        clearMeshes();
        const add = (geometry, layer) => {
            const mesh = new three.Mesh(geometry, new three.MeshBasicMaterial({ map: texture }));
            mesh.layers.set(layer); stage.add(mesh); meshes.push(mesh);
        };
        if ((projection ?? detectProjection(video.videoWidth, video.videoHeight)) === '180') {
            for (const eye of [0, 1]) {
                const geometry = new three.SphereGeometry(50, 64, 48, Math.PI, Math.PI);
                geometry.scale(-1, 1, 1);
                const uv = geometry.attributes.uv, offset = (eye === 1) !== swap ? 0.5 : 0;
                for (let i = 0; i < uv.count; i++) uv.setX(i, uv.getX(i) * 0.5 + offset);
                add(geometry, eye + 1);
            }
        } else {
            const width = view.W, height = width * (video.videoHeight / video.videoWidth || 9 / 16);
            const geometry = new three.PlaneGeometry(width, height, 64, 1), positions = geometry.attributes.position;
            const radius = view.curve === 2 ? Math.max(view.d, width / 2.6) : view.curve === 1 ? Math.max(view.d * 2, width / 2.6) : 0;
            if (radius) for (let i = 0; i < positions.count; i++) {
                const angle = positions.getX(i) / radius;
                positions.setX(i, radius * Math.sin(angle));
                positions.setZ(i, radius - radius * Math.cos(angle));
            }
            geometry.translate(0, 0, -view.d); geometry.computeBoundingSphere(); add(geometry, 0);
        }
        texture.needsUpdate = true;
    }
    function teardown(reason) {
        if (stopped) return;
        stopped = true; phase = 'stopped';
        video.pause();
    video.removeAttribute('src');
        video.load(); video.remove();
        if (renderer) renderer.setAnimationLoop(null);
        for (const { controller, listeners } of controllers) {
            for (const [name, fn] of Object.entries(listeners)) controller.removeEventListener(name, fn);
            scene?.remove(controller);
        }
        controllers = [];
        if (panelMesh) { scene.remove(panelMesh); panelMesh.geometry.dispose(); panelMesh.material.dispose(); }
        if (flashMesh) { scene.remove(flashMesh); flashMesh.geometry.dispose(); flashMesh.material.dispose(); }
        panelTexture?.dispose(); flashTexture?.dispose();
        if (stage) clearMeshes();
        texture?.dispose();
        if (loading) { loading.geometry.dispose(); loading.material.dispose(); }
        loadingTexture?.dispose();
        const oldSession = session; session = null;
        const oldRenderer = renderer;
        const disposeRenderer = () => { if (oldRenderer) { oldRenderer.dispose(); oldRenderer.forceContextLoss(); } };
        if (oldSession && reason !== 'session-end') {
            try { Promise.resolve(oldSession.end()).then(disposeRenderer, disposeRenderer); }
            catch { disposeRenderer(); }
        } else disposeRenderer();
        active = null;
        onExit({ reason });
    }
    function end(reason) {
        if (stopped) return;
        teardown(reason === 'load-failed' ? 'enter-failed' : reason);
        if (reason === 'error' || reason === 'enter-failed' || reason === 'load-failed') {
            const key = reason === 'error' ? 'fail_media' : reason === 'enter-failed' ? 'fail_enter' : 'fail_load';
            toast(t(`showcase.vr_player.${key}`), 'error', 8000, { label: t('showcase.vr.web_fallback'), onClick: () => {
                if (deps.webPlay) deps.webPlay(path);
                else import('../play-video.js').then(({ playVideo }) => playVideo.call({ showToast: toast }, path));
            } });
        }
    }
    const handle = {
        exit: () => end('user'),
        state,
        setSwap(value) { swap = Boolean(value); remember(); build(); },
        setProjection(value) { projection = value; remember(); build(); },
    };
    const isVr = () => (projection ?? detectProjection(video.videoWidth, video.videoHeight)) === '180';
    function placeMesh(mesh, drop) {
        const position = new three.Vector3(), quaternion = new three.Quaternion();
        (session ? renderer.xr.getCamera() : camera).matrixWorld.decompose(position, quaternion, new three.Vector3());
        const placed = placeInFront(position, quaternion, { drop, dist: 1.4 });
        mesh.position.set(placed.position.x, placed.position.y, placed.position.z);
        mesh.lookAt(position);
    }
    function showPanel(now) {
        if (!panel) return;
        placeMesh(panelMesh, isVr() ? 0.62 : 0.5);
        panel.show(now);
    }
    active = handle;
    video.addEventListener('error', () => end('error'));
    video.addEventListener('loadedmetadata', () => { if (video.videoWidth === 0) end('error'); else build(); });
    video.addEventListener('ended', () => {
        const next = onEnded({ index: partIndex, count: parts.length });
        if (next.action === 'next') { partIndex = next.index; loadPartKeys(); phase = 'loading'; video.src = parts[partIndex].url; video.play().catch(() => {}); }
        else { video.pause(); showPanel(frameNow); onSummon(); }
    });
    Promise.resolve(playPromise).catch(() => {});
    async function start() {
        try {
            try { session = await request; }
            catch (error) {
                if (error.name !== 'InvalidStateError') throw error;
                await new Promise(resolve => setTimeout(resolve, 1000));
                if (stopped) return;
                session = await nav.xr.requestSession('immersive-vr', { optionalFeatures: ['local-floor', 'hand-tracking'] });
            }
            if (stopped) { await session.end(); session = null; return; }
        } catch { end('enter-failed'); return; }
        session.addEventListener('end', () => end('session-end'));
        session.addEventListener('visibilitychange', () => {
      if (session.visibilityState !== 'visible') video.pause();
        });
        try {
            phase = 'loading'; three = await loadThree();
            if (stopped) return;
            view = { ...view, ...readMemory(storage, 'oa-vr-view') };
            renderer = new three.WebGLRenderer({ antialias: true }); renderer.xr.enabled = true; renderer.xr.setReferenceSpaceType('local');
            scene = new three.Scene(); camera = new three.PerspectiveCamera(95, 16 / 9, 0.05, 200); stage = new three.Group(); scene.add(stage);
            stage.rotation.order = 'YXZ';
            texture = new three.VideoTexture(video);
            texture.colorSpace = three.SRGBColorSpace;
            const canvas = doc.createElement('canvas'); canvas.width = 640; canvas.height = 110;
            const context = canvas.getContext('2d');
            context.fillStyle = 'white';
            context.font = '48px sans-serif';
            context.textAlign = 'center';
            context.fillText(t('showcase.vr_player.loading'), 320, 70);
            loadingTexture = new three.CanvasTexture(canvas);
            loading = new three.Mesh(
                new three.PlaneGeometry(0.64, 0.11),
                new three.MeshBasicMaterial({ map: loadingTexture, transparent: true, depthTest: false }),
            );
            loading.position.z = -1.4; scene.add(loading); build();
            // The legacy session fixture supplies a minimal canvas and no XR controllers.
            if (context.clearRect && renderer.xr.getController) {
                const panelCanvas = doc.createElement('canvas'); panelCanvas.width = 1200; panelCanvas.height = 500;
                const panelContext = panelCanvas.getContext('2d'); panelTexture = new three.CanvasTexture(panelCanvas);
                panelMesh = new three.Mesh(
                    new three.PlaneGeometry(1.8, 0.75),
                    new three.MeshBasicMaterial({ map: panelTexture, transparent: true, depthTest: false }),
                );
                panelMesh.position.z = -2; panelMesh.position.y = -0.65; panelMesh.visible = false; scene.add(panelMesh);
                panel = createPanel({ ctx: panelContext, width: 1200, height: 500, t, texture: panelTexture, mesh: panelMesh });
                const flashCanvas = doc.createElement('canvas'); flashCanvas.width = 600; flashCanvas.height = 80;
                const flashContext = flashCanvas.getContext('2d'); flashTexture = new three.CanvasTexture(flashCanvas);
                flashMesh = new three.Mesh(
                    new three.PlaneGeometry(0.9, 0.12),
                    new three.MeshBasicMaterial({ map: flashTexture, transparent: true, depthTest: false }),
                );
                flashMesh.position.z = -1.5; flashMesh.position.y = -0.35; flashMesh.visible = false; scene.add(flashMesh);
                const seek = target => {
                    video.currentTime = target;
                    ab.onManualSeek(target);
                };
                const togglePlay = () => {
                    if (video.paused) {
                        if (video.ended) video.currentTime = 0;
                        video.play().catch(() => {});
                        return true;
                    }
                    video.pause();
                    return false;
                };
                const recenter = () => {
                    const position = new three.Vector3(), quaternion = new three.Quaternion();
                    (session ? renderer.xr.getCamera() : camera).matrixWorld.decompose(position, quaternion, new three.Vector3());
                    const pose = recenterPose(position, quaternion);
                    stage.position.copy(pose.position);
                    stage.rotation.set(pose.tilt, pose.yaw, 0);
                    if (panel.visible()) showPanel(frameNow);
                };
                const saveView = () => writeMemory(storage, 'oa-vr-view', view);
                const activate = (id, now) => {
                    const skips = { seek_m60: -60, seek_m10: -10, seek_p10: 10, seek_p60: 60 };
                    if (id in skips) input.skip(skips[id], now);
                    else if (id === 'play') togglePlay();
                    else if (id === 'leave') handle.exit();
                    else if (id === 'more') more = !more;
                    else if (id === 'ab') {
                        const result = ab.press(video.currentTime);
                        if (result) video.currentTime = result.seekTo;
                    }
                    else if (id === 'swap') handle.setSwap(!swap);
                    else if (id === 'proj_toggle') handle.setProjection(isVr() ? 'flat' : '180');
                    else if (id === 'recenter') recenter();
                    else if (id === 'tilt_up' || id === 'tilt_down') stage.rotation.x += id === 'tilt_up' ? 0.1 : -0.1;
                    else if (id.startsWith('curve_')) {
                        view.curve = { curve_flat: 0, curve_mild: 1, curve_curve: 2 }[id];
                        build();
                        saveView();
                    }
                    else if (id === 'size_down' || id === 'size_up') {
                        view.W = Math.max(0.5, view.W + (id === 'size_up' ? 0.2 : -0.2));
                        build();
                        saveView();
                    }
                    else if (id === 'dist_in' || id === 'dist_out') {
                        view.d = Math.max(0.5, view.d + (id === 'dist_out' ? 0.2 : -0.2));
                        build();
                        saveView();
                    }
                    else if (id === 'part_prev' || id === 'part_next') {
                        const next = step(partIndex, parts.length, id === 'part_prev' ? -1 : 1);
                        if (next !== partIndex) {
                            partIndex = next;
                            loadPartKeys();
                            video.src = parts[next].url;
                            video.play().catch(() => {});
                        }
                    }
                    panel.touch(now);
                };
                input = createInput({
                    t,
                    getCurrent: () => video.currentTime,
                    getDuration: () => video.duration || 0,
                    getKeys: () => keys,
                    seekTo: seek,
                    isPanelVisible: () => panel.visible(),
                    touchPanel: () => panel.touch(frameNow),
                    summon: () => showPanel(frameNow),
                    flash: text => {
                        flashContext.clearRect(0, 0, 600, 80);
                        flashContext.fillStyle = 'white';
                        flashContext.font = '36px sans-serif';
                        flashContext.textAlign = 'center';
                        flashContext.fillText(text, 300, 50);
                        flashTexture.needsUpdate = true;
                        panel.flash(text, frameNow);
                    },
                    togglePlay,
                    recenter,
                    adjust: (y, dt) => {
                        if (isVr()) stage.rotation.x += y * dt * 0.0005;
                        else {
                            view.W = Math.max(0.5, view.W - y * dt * 0.001);
                            build();
                        }
                    },
                    finishAdjust: saveView,
                    togglePanel: now => panel.visible() ? panel.hide() : showPanel(now),
                    hitPanel: uv => panel.visible() ? panel.hit(uv) : null,
                    progress: uv => panel.visible() ? panel.progress(uv) : null,
                    activate,
                    onManualSeek: target => ab.onManualSeek(target),
                    drag: (dx, dy) => {
                        stage.rotation.y += dx;
                        stage.rotation.x += dy;
                    },
                });
                const raycaster = new three.Raycaster(), matrix = new three.Matrix4();
                const point = controller => {
                    if (!panel.visible()) return null;
                    matrix.identity().extractRotation(controller.matrixWorld);
                    raycaster.ray.origin.setFromMatrixPosition(controller.matrixWorld);
                    raycaster.ray.direction.set(0, 0, -1).applyMatrix4(matrix);
                    return raycaster.intersectObject(panelMesh)[0]?.uv ?? null;
                };
                const aim = controller => {
                    matrix.identity().extractRotation(controller.matrixWorld);
                    const direction = new three.Vector3(0, 0, -1).applyMatrix4(matrix);
                    return { x: direction.x, y: direction.y };
                };
                for (let i = 0; i < 2; i++) {
                    const controller = renderer.xr.getController(i);
                    let source = null, held = false;
                    const listeners = {
                        connected: event => { source = event.data; },
                        disconnected: () => { source = null; held = false; },
                        selectstart: () => {
                            held = true;
                            input.selectStart(point(controller), aim(controller));
                        },
                        selectend: () => {
                            held = false;
                            input.selectEnd(point(controller), frameNow);
                        },
                    };
                    for (const [name, fn] of Object.entries(listeners)) controller.addEventListener(name, fn);
                    scene.add(controller);
                    controllers.push({
                        controller,
                        listeners,
                        pad: () => source?.gamepad,
                        move: () => {
                            const uv = point(controller);
                            if (uv) panel.touch(frameNow);
                            if (held) input.selectMove(uv, aim(controller));
                            return uv ? panel.hit(uv) ?? (panel.progress(uv) !== null ? 'progress' : null) : null;
                        },
                    });
                }
            }
            await renderer.xr.setSession(session);
            if (stopped) return;
            let lastPanelDraw = 0, lastPanelState = null, lastVideoTime = video.currentTime;
            renderer.setAnimationLoop(now => {
                frameNow = now;
                if (video.readyState >= 2 && video.currentTime !== lastVideoTime) {
                    lastVideoTime = video.currentTime;
                    texture.needsUpdate = true;
                }
                if (video.readyState >= 2 && phase !== 'playing') {
                    loading.visible = false;
                    phase = 'playing';
                }
                if (input && panel) {
                    const targets = controllers.map(c => c.move());
                    input.tick({
                        pads: controllers.map(c => c.pad()).filter(Boolean),
                        now,
                        dt: lastFrame ? now - lastFrame : 0,
                    });
                    panel.tick(now, !video.paused);
                    const vr = (projection ?? detectProjection(video.videoWidth, video.videoHeight)) === '180';
                    panelMesh.scale.setScalar(vr ? 0.75 : 1);
                    if (panel.visible()) {
                        const dragging = input.isDraggingProgress(), abState = ab.state();
                        const panelState = JSON.stringify([targets, dragging, vr, video.paused, video.ended, abState, more, partIndex, parts.length, swap, video.duration]);
                        if (panelState !== lastPanelState || now - lastPanelDraw >= 250) {
                            panel.draw({
                                dragging, vr, paused: video.paused, ended: video.ended, abState, more,
                                multiPart: parts.length > 1, partIndex, partCount: parts.length,
                                current: video.currentTime, duration: video.duration, title: path.split(/[\\/]/).pop(),
                            });
                            lastPanelState = panelState;
                            lastPanelDraw = now;
                        }
                    } else lastPanelState = null;
                    const showFlash = Boolean(panel.flashText()) && !panel.visible();
                    if (showFlash && !flashMesh.visible) placeMesh(flashMesh, vr ? 0.4 : 0.34);
                    flashMesh.visible = showFlash;
                    const loop = ab.onTime(video.currentTime);
                    if (loop) video.currentTime = loop.seekTo;
                }
                lastFrame = now;
                renderer.render(scene, camera);
            });
            loadKeys(path);
            get('parts', path).then(partData => {
                if (stopped) return;
                const oldIndex = partIndex;
                if (Array.isArray(partData.parts) && partData.parts.length) { parts = partData.parts; partIndex = partData.index ?? 0; }
                if (partIndex !== oldIndex) loadKeys(path);
                memoryKey = videoMemoryKey(path, parts);
                const saved = readMemory(storage, memoryKey);
                swap = Boolean(saved.swap);
                projection = saved.projection ?? null;
                build();
            });
        } catch { end('load-failed'); }
    }
    start();
    return handle;
}
