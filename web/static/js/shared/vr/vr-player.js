import { detectProjection } from './vr-projection.js';
import { onEnded } from './vr-playlist.js';
import { createInput } from './vr-input.js';
import { createTray } from './vr-tray.js';
import { TRAY_CANVAS, TRAY_DIST_M, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { createActions } from './vr-actions.js';
import { videoMemoryKey, readMemory, writeMemory } from './vr-memory.js';
import { nextCurve, stepZoom, stepZoomVr, normalizeView, DEFAULT_VIEW, D_FIXED } from './vr-view.js';
import { createEyeGeometry, applyZoom } from './vr-sphere.js';
import { titleOf } from './vr-format.js';
import { createPointers, padActive } from './vr-pointer.js';
import { createGestures } from './vr-gesture.js';
import { createHud, HUD_CANVAS, HUD_DROP_RAD, HUD_DIST_M } from './vr-hud.js';
import { parseDiag, diagBadge } from './vr-diag.js';
import {
    createUploader, configureUiTexture, uiTexturePx,
    TRAY_TEX_SCALE, OLD_TRAY_TEX_SCALE,
} from './vr-upload.js';
import { createFeed } from './vr-feed.js';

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

    let session = null, renderer = null, texture = null, stage = null, scene = null, camera = null;
    let meshes = [], stopped = false, phase = 'entering', parts = [{ url: videoUrl(path) }],
        partIndex = 0, keys = [], swap = false, projection = null, three = null;
    let view = { ...DEFAULT_VIEW };
    let memoryKey = '', number = '', tray = null, input = null, trayMesh = null, trayTexture = null;
    let hud = null, hudMesh = null, hudTexture = null, hudView = { mode: null, text: '' };
    let controllers = [], frameNow = 0, keyRequest = 0;
    let firstPlay = true, actions = null, waiting = false;
    let pointers = null, hover = null, gestures = null, hoverFrac = null, barFracOf = null;
    let zoomed = false, lastNow = null, loopFrames = 0;
    let uploader = null, notice = null, feed = null;
    const diag = parseDiag('', (() => { try { return storage.getItem('oa-vr-diag'); } catch { return null; } })());
    const badge = diagBadge(diag);
    const trayTitle = () => titleOf({ path, number });
    const state = () => ({
        phase, partIndex, partCount: parts.length, swap, projection, keys,
        panelVisible: tray?.visible() ?? false,
        hud: { mode: hudView.mode, text: hudView.text },
        tray: {
            visible: tray?.visible() ?? false, hover, hoverFrac,
            pressed: gestures?.pressed() ?? null, mark: gestures?.mark() ?? null, scrub: gestures?.scrub() ?? null,
            seekTarget: input?.hudState()?.seekTarget ?? null, title: trayTitle(),
        },
        vr: isVr(),
        view: { yaw: stage?.rotation.y ?? 0, tilt: stage?.rotation.x ?? 0, W: view.W, curve: view.curve, Z: view.Z },
        pointers: pointers?.state() ?? [],
        time: { current: video.currentTime, duration: video.duration || 0, paused: video.paused },
        diag: { ...diag },
        notice,
        feed: feed?.state() ?? null,
    });
    function remember() {
        if (!memoryKey) return;
        try { storage.setItem(memoryKey, JSON.stringify({ swap, projection })); } catch { /* storage unavailable */ }
    }
    const saveView = () => writeMemory(storage, 'oa-vr-view', view);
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
        input?.reset();
        const partPath = new URL(parts[partIndex].url, 'http://localhost').searchParams.get('path') ?? path;
        loadKeys(partPath);
    }
    function clearMeshes() {
        for (const mesh of meshes) { stage.remove(mesh); mesh.geometry.dispose(); mesh.material.dispose(); }
        meshes = [];
    }
    function flatGeometry() {
        const width = view.W, height = width * (video.videoHeight / video.videoWidth || 9 / 16);
        const geometry = new three.PlaneGeometry(width, height, 64, 1), positions = geometry.attributes.position;
        const radius = view.curve === 2 ? Math.max(D_FIXED, width / 2.6) : view.curve === 1 ? Math.max(D_FIXED * 2, width / 2.6) : 0;
        if (radius) for (let i = 0; i < positions.count; i++) {
            const angle = positions.getX(i) / radius;
            positions.setX(i, radius * Math.sin(angle));
            positions.setZ(i, radius - radius * Math.cos(angle));
        }
        geometry.translate(0, 0, -D_FIXED); geometry.computeBoundingSphere();
        return geometry;
    }
    function resizeFlat() {
        if (!meshes[0] || isVr()) return;
        const old = meshes[0].geometry;
        meshes[0].geometry = flatGeometry();
        old.dispose();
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
                add(createEyeGeometry(three, { eye, swap, Z: view.Z }), eye + 1);
            }
        } else {
            add(flatGeometry(), 0);
        }
        feed?.request();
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
        if (hudMesh) { scene.remove(hudMesh); hudMesh.geometry.dispose(); hudMesh.material.dispose(); }
        trayTexture?.dispose(); hudTexture?.dispose();
        if (stage) clearMeshes();
        feed?.dispose();
        texture?.dispose();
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
            clearColor() {
                if (!renderer || !three) return null;
                return { hex: renderer.getClearColor(new three.Color()).getHex(), alpha: renderer.getClearAlpha() };
            },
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
    video.addEventListener('waiting', () => { waiting = true; });
    video.addEventListener('playing', () => { waiting = false; });
    video.addEventListener('seeked', () => { waiting = false; feed?.onSeeked(); });
    video.addEventListener('canplay', () => { waiting = false; });
    video.addEventListener('loadedmetadata', () => { if (video.videoWidth === 0) end('error'); else build(); });
    video.addEventListener('ended', () => {
        const next = onEnded({ index: partIndex, count: parts.length });
        if (next.action === 'next') {
            partIndex = next.index; loadPartKeys(); phase = 'loading';
            video.src = parts[partIndex].url; feed?.freezeSource(); video.play().catch(() => {});
        }
        else { gestures?.cancel(); input?.reset(); video.pause(); openTray(frameNow); onSummon(); }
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
            if (session.visibilityState !== 'visible') { video.pause(); gestures?.cancel(); }
        });
        try {
            phase = 'loading'; three = await loadThree();
            if (stopped) return;
            view = normalizeView(readMemory(storage, 'oa-vr-view'));
            renderer = new three.WebGLRenderer({ antialias: diag.aa }); renderer.xr.enabled = true; renderer.xr.setReferenceSpaceType('local');
            renderer.setClearColor?.(0x000000, 1);
            scene = new three.Scene(); camera = new three.PerspectiveCamera(95, 16 / 9, 0.05, 200); stage = new three.Group(); scene.add(stage);
            stage.rotation.order = 'YXZ';
            feed = createFeed({ three, video, diag });
            texture = feed.texture;
            texture.colorSpace = three.SRGBColorSpace;
            const canvas = doc.createElement('canvas');
            const context = canvas.getContext('2d');
            build();
            // The legacy session fixture supplies a minimal canvas and no XR controllers.
            if (context.clearRect && renderer.xr.getController) {
                uploader = createUploader({ renderer, diag });
                const trayScale = diag.oldTray ? OLD_TRAY_TEX_SCALE : TRAY_TEX_SCALE;
                const trayPx = uiTexturePx(TRAY_CANVAS, trayScale);
                const trayCanvas = doc.createElement('canvas'); trayCanvas.width = trayPx.w; trayCanvas.height = trayPx.h;
                const trayContext = trayCanvas.getContext('2d'); trayTexture = new three.CanvasTexture(trayCanvas);
                configureUiTexture(trayTexture, three, { mipmaps: diag.oldTray });
                const trayH = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
                trayMesh = new three.Mesh(
                    new three.PlaneGeometry(TRAY_WIDTH_M, trayH),
                    new three.MeshBasicMaterial({ map: trayTexture, transparent: true, depthTest: false }),
                );
                trayMesh.renderOrder = 10; trayMesh.visible = false; scene.add(trayMesh);
                tray = createTray({ ctx: trayContext, Path2D: deps.Path2D ?? globalThis.Path2D, t, scale: trayScale });
                const hudPx = uiTexturePx(HUD_CANVAS, TRAY_TEX_SCALE);
                const hudCanvas = doc.createElement('canvas'); hudCanvas.width = hudPx.w; hudCanvas.height = hudPx.h;
                const hudContext = hudCanvas.getContext('2d'); hudTexture = new three.CanvasTexture(hudCanvas);
                configureUiTexture(hudTexture, three, { mipmaps: false });
                hudMesh = new three.Mesh(
                    new three.PlaneGeometry(0.64, 0.128),
                    new three.MeshBasicMaterial({ map: hudTexture, transparent: true, depthTest: false }),
                );
                hudMesh.renderOrder = 9; hudMesh.visible = false; scene.add(hudMesh);
                hud = createHud({ ctx: hudContext, t, scale: TRAY_TEX_SCALE });
                const seek = target => { video.currentTime = target; feed?.freezeSeek(); };
                const togglePlay = () => {
                    if (video.paused) {
                        if (video.ended) { input?.reset(); seek(0); }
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
                const toggleTray = now => { if (tray.visible()) { gestures.cancel(); tray.hide(); } else openTray(now); };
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
                        partIndex = i; loadPartKeys();
                        video.src = parts[i].url; feed?.freezeSource(); video.play().catch(() => {});
                    },
                });
                input = createInput({
                    getCurrent: () => video.currentTime,
                    getDuration: () => video.duration || 0,
                    getKeys: () => keys,
                    seekTo: seek,
                    toggleTray,
                    exit: () => handle.exit(),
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
                    getKeys: () => keys, seekTo: t => { input?.reset(); seek(t); }, run: (id, now) => actions.run(id, now), togglePlay,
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
                    controllers.push({ controller, listeners, pad: () => source?.gamepad, hand: () => source?.handedness });
                }
            }
            await renderer.xr.setSession(session);
            if (stopped) return;
            renderer.setAnimationLoop(now => {
                frameNow = now;
                feed.poll();
                if (video.readyState >= 2 && phase !== 'playing') {
                    phase = 'playing';
                    if (firstPlay) { firstPlay = false; openTray(now, true); }
                }
                if (input && tray) {
                    loopFrames += 1;
                    if (loopFrames === (deps.recenterFrames ?? 10)) actions.run('center', now);
                    hover = pointers.frame(controllers.map(c => padActive(c.pad())));
                    gestures?.frame(now);
                    if (stopped) return;
                    hoverFrac = (hover === 'bar' && gestures?.scrub() == null) ? barFracOf?.(pointers.active()) : null;
                    const { y } = input.tick({
                        pads: controllers.map(c => { const pad = c.pad(); return pad ? { pad, hand: c.hand() } : null; }),
                        now,
                    });
                    const dtMs = lastNow == null ? 0 : now - lastNow; lastNow = now;
                    if (!isVr() && y !== 0) { view.W = stepZoom(view.W, y, dtMs); zoomed = true; resizeFlat(); }
                    else if (isVr() && y !== 0) {
                        view.Z = stepZoomVr(view.Z, y, dtMs); zoomed = true;
                        let rebuild = false;
                        for (let eye = 0; eye < meshes.length; eye++) {
                            if (applyZoom(meshes[eye].geometry, { eye, swap, Z: view.Z }) === 'rebuild') rebuild = true;
                        }
                        if (rebuild) build();
                    }
                    else if (zoomed && y === 0) { zoomed = false; saveView(); }
                    if (stopped) return;
                    const hs = input.hudState();
                    const h = hud.draw({
                        seeking: video.seeking || phase !== 'playing' || waiting,
                        trayVisible: tray.visible(), seekDelta: hs.seekDelta, seekTarget: hs.seekTarget,
                        exit: hs.exit, hudOverTray: diag.hudOverTray,
                    }, now);
                    hudView = { mode: h.mode, text: h.text };
                    notice = (h.loading && tray.visible()) ? t('showcase.vr_player.loading') : null;
                    if (h.mode != null) placeMesh(hudMesh, HUD_DROP_RAD, HUD_DIST_M);
                    hudMesh.visible = h.mode != null;
                    if (h.redrawn) uploader.upload(hudTexture);
                    tray.tick(now, { playing: !video.paused, pointed: pointers.pointing(), dragging: gestures?.scrub() != null || gestures?.dragging() || hs.seekDelta !== 0 });
                    trayMesh.visible = tray.visible();
                    if (tray.visible()) {
                        const s = {
                            vr: isVr(), partCount: parts.length, partIndex, paused: video.paused, ended: video.ended,
                            current: video.currentTime, duration: video.duration, curve: view.curve, swap,
                            hover, hoverFrac, pressed: gestures?.pressed() ?? null, mark: gestures?.mark() ?? null,
                            scrub: gestures?.scrub() ?? null, seekTarget: hs.seekTarget, title: trayTitle(),
                            notice, diagBadge: badge,
                        };
                        if (tray.draw(s, now)) uploader.upload(trayTexture);
                    }
                }
                feed.flush();
                renderer.render(scene, camera);
            });
            loadKeys(path);
            get('parts', path).then(partData => {
                if (stopped) return;
                const oldIndex = partIndex;
                if (Array.isArray(partData.parts) && partData.parts.length) { parts = partData.parts; partIndex = partData.index ?? 0; }
                if (partIndex !== oldIndex) loadKeys(path);
                number = typeof partData.number === 'string' ? partData.number : '';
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
