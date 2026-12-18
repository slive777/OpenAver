import { detectProjection } from './vr-projection.js';
import { onEnded } from './vr-playlist.js';
import { createInput } from './vr-input.js';
import { createTray } from './vr-tray.js';
import { TRAY_CANVAS, TRAY_DIST_M, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { createActions } from './vr-actions.js';
import { videoMemoryKey, readMemory, writeMemory } from './vr-memory.js';
import { nextCurve } from './vr-view.js';
import { titleOf } from './vr-format.js';
import { createPointers, padActive } from './vr-pointer.js';
import { createGestures } from './vr-gesture.js';

const TRAY_DROP_RAD = 25 * Math.PI / 180;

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
    let memoryKey = '', tray = null, input = null, trayMesh = null, trayTexture = null, flashMesh = null, flashTexture = null;
    let controllers = [], frameNow = 0, lastFrame = 0, keyRequest = 0;
    let flashText = '', flashUntil = 0, firstPlay = true, actions = null;
    let pointers = null, hover = null, gestures = null, hoverFrac = null, barFracOf = null;
    const state = () => ({
        phase, partIndex, partCount: parts.length, swap, projection, keys,
        panelVisible: tray?.visible() ?? false,
        tray: {
            visible: tray?.visible() ?? false, hover, hoverFrac,
            pressed: gestures?.pressed() ?? null, mark: gestures?.mark() ?? null, scrub: gestures?.scrub() ?? null,
        },
        view: { yaw: stage?.rotation.y ?? 0, tilt: stage?.rotation.x ?? 0 },
        pointers: pointers?.state() ?? [],
        time: { current: video.currentTime, duration: video.duration || 0, paused: video.paused },
    });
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
        gestures?.reset();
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
        gestures?.reset();
        video.pause();
    video.removeAttribute('src');
        video.load(); video.remove();
        if (renderer) renderer.setAnimationLoop(null);
        for (const { controller, listeners } of controllers) {
            for (const [name, fn] of Object.entries(listeners)) controller.removeEventListener(name, fn);
            scene?.remove(controller);
        }
        controllers = [];
        pointers?.dispose(); pointers = null; hover = null;
        if (trayMesh) { scene.remove(trayMesh); trayMesh.geometry.dispose(); trayMesh.material.dispose(); }
        if (flashMesh) { scene.remove(flashMesh); flashMesh.geometry.dispose(); flashMesh.material.dispose(); }
        trayTexture?.dispose(); flashTexture?.dispose();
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
        probe: {
            head() {
                if (!three || !renderer || !camera) return null;
                const { position, quaternion } = headPose();
                const dir = new three.Vector3(0, 0, -1).applyQuaternion(quaternion);
                return { position: { x: position.x, y: position.y, z: position.z }, dir: { x: dir.x, y: dir.y, z: dir.z }, yaw: Math.atan2(-dir.x, -dir.z) };
            },
            trayPose() {
                if (!trayMesh || !three) return null;
                const center = trayMesh.getWorldPosition(new three.Vector3());
                const normalDir = new three.Vector3(0, 0, 1).applyQuaternion(trayMesh.getWorldQuaternion(new three.Quaternion())).normalize();
                return { center: { x: center.x, y: center.y, z: center.z }, normalDir: { x: normalDir.x, y: normalDir.y, z: normalDir.z } };
            },
            trayPoint(id, frac) { return pointers?.trayPoint(id, frac) ?? null; },
            controller(i) { return pointers?.pose(i) ?? null; },
        },
    };
    const isVr = () => (projection ?? detectProjection(video.videoWidth, video.videoHeight)) === '180';
    function headPose() {
        const position = new three.Vector3(), quaternion = new three.Quaternion();
        (session ? renderer.xr.getCamera() : camera).matrixWorld.decompose(position, quaternion, new three.Vector3());
        return { position, quaternion };
    }
    function placeMesh(mesh, drop, dist) {
        const { position, quaternion } = headPose();
        const placed = placeInFront(position, quaternion, { drop, dist });
        mesh.position.set(placed.position.x, placed.position.y, placed.position.z);
        mesh.lookAt(position);
    }
    function openTray(now, entry = false) {
        if (!tray) return;
        placeMesh(trayMesh, TRAY_DROP_RAD, TRAY_DIST_M);
        entry ? tray.enter(now) : tray.show(now);
        trayMesh.visible = true;
    }
    active = handle;
    video.addEventListener('error', () => end('error'));
    video.addEventListener('loadedmetadata', () => { if (video.videoWidth === 0) end('error'); else build(); });
    video.addEventListener('ended', () => {
        const next = onEnded({ index: partIndex, count: parts.length });
        if (next.action === 'next') { partIndex = next.index; loadPartKeys(); phase = 'loading'; video.src = parts[partIndex].url; video.play().catch(() => {}); }
        else { gestures?.cancel(); video.pause(); openTray(frameNow); onSummon(); }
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
                const trayCanvas = doc.createElement('canvas'); trayCanvas.width = TRAY_CANVAS.w; trayCanvas.height = TRAY_CANVAS.h;
                const trayContext = trayCanvas.getContext('2d'); trayTexture = new three.CanvasTexture(trayCanvas);
                const trayH = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
                trayMesh = new three.Mesh(
                    new three.PlaneGeometry(TRAY_WIDTH_M, trayH),
                    new three.MeshBasicMaterial({ map: trayTexture, transparent: true, depthTest: false }),
                );
                trayMesh.renderOrder = 10; trayMesh.visible = false; scene.add(trayMesh);
                tray = createTray({ ctx: trayContext, Path2D: deps.Path2D ?? globalThis.Path2D, t });
                const flashCanvas = doc.createElement('canvas'); flashCanvas.width = 600; flashCanvas.height = 80;
                const flashContext = flashCanvas.getContext('2d'); flashTexture = new three.CanvasTexture(flashCanvas);
                flashMesh = new three.Mesh(
                    new three.PlaneGeometry(0.9, 0.12),
                    new three.MeshBasicMaterial({ map: flashTexture, transparent: true, depthTest: false }),
                );
                flashMesh.position.z = -1.5; flashMesh.position.y = -0.35; flashMesh.visible = false; scene.add(flashMesh);
                const seek = target => { video.currentTime = target; };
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
                    const { position, quaternion } = headPose();
                    const pose = recenterPose(position, quaternion);
                    stage.position.copy(pose.position);
                    stage.rotation.set(pose.tilt, pose.yaw, 0);
                    if (tray.visible()) openTray(frameNow);
                };
                const saveView = () => writeMemory(storage, 'oa-vr-view', view);
                actions = createActions({
                    skip: (s, now) => input.skip(s, now),
                    togglePlay,
                    exit: () => handle.exit(),
                    recenter,
                    toggleSwap: () => handle.setSwap(!swap),
                    cycleCurve: () => { view.curve = nextCurve(view.curve); build(); saveView(); },
                    toggleProjection: () => handle.setProjection(isVr() ? 'flat' : '180'),
                    gotoPart: i => {
                        if (i === partIndex || i < 0 || i >= parts.length) return;
                        partIndex = i; loadPartKeys(); video.src = parts[i].url; video.play().catch(() => {});
                    },
                });
                input = createInput({
                    t,
                    getCurrent: () => video.currentTime,
                    getDuration: () => video.duration || 0,
                    getKeys: () => keys,
                    seekTo: seek,
                    isPanelVisible: () => tray.visible(),
                    touchPanel: () => {},
                    summon: () => openTray(frameNow),
                    flash: text => {
                        flashContext.clearRect(0, 0, 600, 80);
                        flashContext.fillStyle = 'white';
                        flashContext.font = '36px sans-serif';
                        flashContext.textAlign = 'center';
                        flashContext.fillText(text, 300, 50);
                        flashTexture.needsUpdate = true;
                        flashText = text; flashUntil = frameNow + 1200;
                    },
                    togglePlay, recenter,
                    adjust: (y, dt) => {
                        if (isVr()) stage.rotation.x += y * dt * 0.0005;
                        else { view.W = Math.max(0.5, view.W - y * dt * 0.001); build(); }
                    },
                    finishAdjust: saveView,
                });
                pointers = createPointers({ three, scene, mesh: trayMesh, isOpen: () => tray.visible(),
                    hitId: uv => tray.hit(uv), layout: () => tray.layout() });
                const trayAxes = () => {
                    const e = trayMesh.matrixWorld.elements;
                    return { center: { x: e[12], y: e[13], z: e[14] }, right: { x: e[0], y: e[1], z: e[2] }, up: { x: e[4], y: e[5], z: e[6] } };
                };
                barFracOf = i => {
                    const ray = pointers.pose(i); if (!ray) return null;
                    const r = tray.rayToTray(ray, trayAxes());
                    return r.valid ? r.frac : null;
                };
                gestures = createGestures({
                    hitId: i => { const uv = pointers.hit(controllers[i].controller); return uv ? (tray.hit(uv) ?? 'tray') : null; },
                    dir: i => pointers.pose(i)?.dir ?? null,
                    frac: barFracOf,
                    getView: () => ({ yaw: stage.rotation.y, tilt: stage.rotation.x }),
                    setView: v => { stage.rotation.y = v.yaw; stage.rotation.x = v.tilt; },
                    getCurrent: () => video.currentTime, getDuration: () => video.duration || 0,
                    getKeys: () => keys, seekTo: seek, run: (id, now) => actions.run(id, now), togglePlay,
                });
                for (let i = 0; i < 2; i++) {
                    const controller = renderer.xr.getController(i);
                    let source = null;
                    pointers.add(controller);
                    const listeners = {
                        connected: event => { source = event.data; },
                        disconnected: () => { source = null; pointers.forget(controller); gestures.cancel(i); },
                        selectstart: () => { gestures.press(i, frameNow); },
                        selectend: () => { gestures.release(i, frameNow); },
                    };
                    for (const [name, fn] of Object.entries(listeners)) controller.addEventListener(name, fn);
                    scene.add(controller);
                    controllers.push({ controller, listeners, pad: () => source?.gamepad });
                }
            }
            await renderer.xr.setSession(session);
            if (stopped) return;
            let lastVideoTime = video.currentTime;
            renderer.setAnimationLoop(now => {
                frameNow = now;
                if (video.readyState >= 2 && video.currentTime !== lastVideoTime) {
                    lastVideoTime = video.currentTime;
                    texture.needsUpdate = true;
                }
                if (video.readyState >= 2 && phase !== 'playing') {
                    loading.visible = false;
                    phase = 'playing';
                    if (firstPlay) { firstPlay = false; openTray(now, true); }
                }
                if (input && tray) {
                    hover = pointers.frame(controllers.map(c => padActive(c.pad())));
                    gestures?.frame(now);
                    hoverFrac = (hover === 'bar' && gestures?.scrub() == null) ? barFracOf?.(pointers.active()) : null;
                    input.tick({
                        pads: controllers.map(c => c.pad()).filter(Boolean),
                        now,
                        dt: lastFrame ? now - lastFrame : 0,
                    });
                    tray.tick(now, { playing: !video.paused, pointed: pointers.pointing(), dragging: gestures?.scrub() != null });
                    trayMesh.visible = tray.visible();
                    if (tray.visible()) {
                        const s = {
                            vr: isVr(), partCount: parts.length, partIndex, paused: video.paused, ended: video.ended,
                            current: video.currentTime, duration: video.duration, curve: view.curve, swap,
                            hover, hoverFrac, pressed: gestures?.pressed() ?? null, mark: gestures?.mark() ?? null,
                            scrub: gestures?.scrub() ?? null, seekTarget: null, title: titleOf({ path }),
                        };
                        if (tray.draw(s, now)) trayTexture.needsUpdate = true;
                    }
                    if (flashUntil && now >= flashUntil) { flashUntil = 0; flashText = ''; }
                    const showFlash = Boolean(flashText) && !tray.visible();
                    if (showFlash && !flashMesh.visible) placeMesh(flashMesh, isVr() ? 0.4 : 0.34, 1.4);
                    flashMesh.visible = showFlash;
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
