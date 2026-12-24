import { detectProjection } from './vr-projection.js';
import { onEnded } from './vr-playlist.js';
import { createInput } from './vr-input.js';
import { classifySource, DEFAULT_SOURCE_INFO, createActiveSourcePicker, opensTrayOnPause } from './vr-source.js';
import { createTray } from './vr-tray.js';
import { TRAY_CANVAS, TRAY_DIST_M, TRAY_WIDTH_M } from './vr-tray-layout.js';
import { createZoomFeedback, resetZoom, zoomStepView } from './vr-zoom.js';
import { createActions } from './vr-actions.js';
import { videoMemoryKey, readMemory, writeMemory } from './vr-memory.js';
import { nextCurve, stepZoom, stepZoomVr, normalizeView, DEFAULT_VIEW, D_FIXED } from './vr-view.js';
import { createEyeGeometry, applyZoom } from './vr-sphere.js';
import { titleOf } from './vr-format.js';
import { createPointers, padActive } from './vr-pointer.js';
import { createGestures } from './vr-gesture.js';
import { createHud, HUD_CANVAS, HUD_DROP_RAD, HUD_DIST_M, LOADING_HUD_DELAY_MS } from './vr-hud.js';
import {
    createUploader, createUploadQueue, configureUiTexture, uiTexturePx,
    TRAY_TEX_SCALE,
} from './vr-upload.js';
import { createFeed } from './vr-feed.js';
import { createSwitcher, createPreflight, SWITCH_TIMEOUT_MS } from './vr-switch.js';
import { createWorkLoader } from './vr-work-load.js';
import { normalizeParts } from './vr-work.js';
import { createNotice, NOTICE_MS } from './vr-notice.js';
import { pickButton, createPicker } from './vr-pick.js';
import { createWallLoader } from './vr-wall-load.js';
import { createWalls } from './vr-walls.js';
import { createSimilar } from './vr-similar.js';
import { createStills } from './vr-stills.js';
import { createSubtitleView } from './vr-subtitle-view.js';
import { createSubtitles } from './vr-subtitle.js';
import { createCcMenu, ccMode } from './vr-cc-menu.js';
import { applyQuality, createFrameRate } from './vr-quality.js';

const TRAY_DROP_RAD = 25 * Math.PI / 180;
const EMPTY_WORK = () => ({ video_id: null, user_rating: 0, stills: [], justGold: false });

/** idle loadedmetadata：與上次 build 記下的 src 相同則跳過（換片 commit 後排隊的舊事件） */
function sameBuiltSrc(currentSrc, builtSrc) {
    return Boolean(builtSrc) && (currentSrc || '') === builtSrc;
}

let active = null;
const videoUrl = path => `/api/gallery/video?path=${encodeURIComponent(path)}`;

export function placeInFront(position, quaternion, { drop, dist }) {
    const yaw = recenterPose(position, quaternion).yaw;
    const { x, y, z, w } = quaternion;
    const pitch = Math.asin(Math.max(-1, Math.min(1, 2 * (x * w - y * z))));
    const angle = pitch - drop, horizontal = Math.cos(angle) * dist;
    return { position: { x: position.x - Math.sin(yaw) * horizontal, y: position.y + Math.sin(angle) * dist, z: position.z - Math.cos(yaw) * horizontal }, yaw, pitch };
}

export function centerTilt(pitch) {
    return pitch > 0.35 ? pitch : 0;
}

export function recenterPose(position, quaternion) {
    const { x, y, z, w } = quaternion;
    const m23 = 2 * (y * z - x * w);
    const pitch = Math.asin(-Math.max(-1, Math.min(1, m23)));
    const yaw = Math.abs(m23) < 0.9999999
        ? Math.atan2(2 * (x * z + y * w), 1 - 2 * (x * x + y * y))
        : Math.atan2(2 * (y * w - x * z), 1 - 2 * (y * y + z * z));
    return { position: { x: position.x, y: position.y, z: position.z }, yaw, tilt: centerTilt(pitch) };
}

export function playInVr({ path, onExit = () => {}, onSummon = () => {}, onPick = () => {} }, deps = {}) {
    if (active) return active;
    const doc = deps.document ?? globalThis.document;
    const nav = deps.navigator ?? globalThis.navigator;
    // deps.fetch(...) 以物件方法呼叫時 this 不是 window，直接回傳 globalThis.fetch 會 Illegal invocation；包一層固定 this
    const fetcher = deps.fetch ?? ((input, init) => globalThis.fetch(input, init));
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
    let curPath = path;
    let view = { ...DEFAULT_VIEW };
    let memoryKey = '', number = '', tray = null, input = null, trayMesh = null, trayTexture = null;
    let hud = null, hudMesh = null, hudTexture = null, hudView = { mode: null, text: '' };
    let controllers = [], frameNow = 0, keyRequest = 0;
    const infos = [null, null];
    const visInfos = [null, null], pickActiveSource = createActiveSourcePicker();
    let activeInfo = DEFAULT_SOURCE_INFO;
    let firstPlay = true, actions = null, waiting = false;
    let pointers = null, hover = null, gestures = null, hoverFrac = null, barFracOf = null;
    const zoomFeedback = createZoomFeedback();
    let zoomed = false, lastNow = null, loopFrames = 0;
    const recenterAt = deps.recenterFrames ?? 10;
    const centerPose = { position: { x: 0, y: 0, z: 0 }, yaw: 0, tilt: 0 };
    let uploader = null, notice = null, feed = null;
    let walls = null, wallQueue = null, similar = null, stills = null;
    let subtitleView = null;
    let ccMenu = null;
    const trayAnchor = { head: { x: 0, y: 0, z: 0 }, yaw: 0, pitch: 0 };
    let work = EMPTY_WORK(), builds = 0, switcher = null, workLoader = null;
    let builtSrc = '';
    const noticeState = createNotice({ noticeMs: deps.noticeMs ?? NOTICE_MS, loadingDelayMs: LOADING_HUD_DELAY_MS });
    const justGoldPaths = new Set();
    const syncJustGold = () => { work = { ...work, justGold: justGoldPaths.has(curPath) }; };
    const picker = createPicker({
        fetch: fetcher,
        getWork: () => work,
        getPath: () => curPath,
        patchWork: (f) => { work = { ...work, ...f }; },
        onPick: (p) => { try { onPick(p); } catch { /* 頁面同步失敗不影響 VR */ } similar?.syncRating(p); },
        onFail: () => { if (!stopped && switchIdle()) noticeState.fail('pick_failed'); },
        justGoldPaths,
    });
    const trayTitle = () => titleOf({ path: curPath, number });
    const subtitles = createSubtitles({ fetch: fetcher, storage, setTimer: (fn, ms) => globalThis.setTimeout(fn, ms), clearTimer: (id) => globalThis.clearTimeout(id), onEpoch: (reason) => { subtitleView?.resetCue(); if (reason === 'target') ccMenu?.close(); } });
    const readSubSource = () => { subtitles.setTarget(subTargetPath()); return subtitles.read(video.currentTime); };
    const switchIdle = () => !switcher || switcher.state().phase === 'idle';
    const idleOnly = (fn) => (...args) => { if (!switchIdle()) return; return fn(...args); };
    let autoProjection = 'flat';
    const liveVr = () => {
        if (video.videoWidth > 0) autoProjection = detectProjection(video.videoWidth, video.videoHeight);
        return (projection ?? autoProjection) === '180';
    };
    const isVr = () => {
        const st = switcher?.state();
        if (st?.from) return st.from.vr;
        return liveVr();
    };
    const state = () => ({
        phase, partIndex, partCount: parts.length, swap, projection, keys,
        input: { kind: activeInfo.kind },
        path: curPath,
        hud: { mode: hudView.mode, text: hudView.text },
        tray: {
            visible: tray?.visible() ?? false, hover, hoverFrac,
            mark: gestures?.mark() ?? null, scrub: gestures?.scrub() ?? null,
            seekTarget: input?.hudState()?.seekTarget ?? null, title: trayTitle(),
        },
        vr: isVr(),
        view: {
            yaw: stage?.rotation.y ?? 0,
            tilt: stage?.rotation.x ?? 0,
            pos: { x: stage?.position.x ?? 0, y: stage?.position.y ?? 0, z: stage?.position.z ?? 0 },
            W: view.W, curve: view.curve, Z: view.Z,
        },
        time: { current: video.currentTime, duration: video.duration || 0, paused: video.paused },
        notice,
        feed: feed?.state() ?? null,
        work,
        builds,
        switch: switcher?.state() ?? { phase: 'idle', seq: 0, touched: false, from: null, pauseIntent: false },
        wall: walls?.state() ?? { open: null, cards: [], queue: 0, hover: null },
        sub: { ...(subtitleView?.state() ?? { visible: false, placement: 'hidden', uploads: 0, want: null, drawn: null }), ...subtitles.state() },
        cc: ccMenu?.state() ?? { open: false, visible: false, rows: 0 },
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
        // 作廢進行中的 loadWork，避免舊片 keys 在接段後覆寫
        workLoader?.bump();
        gestures?.reset();
        input?.reset();
        const partPath = new URL(parts[partIndex].url, 'http://localhost').searchParams.get('path') ?? curPath;
        loadKeys(partPath);
    }
    function playPart(i) {
        partIndex = i; loadPartKeys(); phase = 'loading'; noticeState.clear(frameNow);
        video.src = parts[i].url; feed?.freezeSource(); video.play().catch(() => {});
    }
    const partBroken = () => Boolean(video.error) || (video.readyState >= 1 && !video.videoWidth);
    function applyWorkPayload(payload) {
        if (stopped) return;
        if (payload.kind === 'keys' || (payload.keys && !payload.parts)) {
            if (Array.isArray(payload.keys)) keys = payload.keys;
            return;
        }
        const pd = payload.parts;
        if (!pd) return;
        const oldIndex = partIndex;
        if (Array.isArray(pd.parts) && pd.parts.length) {
            parts = pd.parts;
            partIndex = pd.index ?? 0;
        }
        number = payload.number || (typeof pd.number === 'string' ? pd.number : '');
        work = payload.work ?? EMPTY_WORK();
        syncJustGold();
        memoryKey = videoMemoryKey(curPath, parts);
        const saved = readMemory(storage, memoryKey);
        swap = Boolean(saved.swap);
        projection = saved.projection ?? null;
        if (partIndex !== oldIndex) loadKeys(curPath);
        build();
    }
    function loadWork(requestPath) {
        if (!workLoader) return;
        const expectSeq = workLoader.bump();
        keys = [];
        work = EMPTY_WORK();
        workLoader.load(requestPath, { seq: expectSeq });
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
    function zoomApply(next) {
        view = next;
        if (!liveVr()) resizeFlat();
        else {
            let rebuild = false;
            for (let eye = 0; eye < meshes.length; eye++) {
                if (applyZoom(meshes[eye].geometry, { Z: view.Z }) === 'rebuild') rebuild = true;
            }
            if (rebuild) build();
        }
    }
    function build() {
        if (!stage || !texture) return;
        clearMeshes();
        const add = (geometry, layer) => {
            const mesh = new three.Mesh(geometry, new three.MeshBasicMaterial({ map: texture }));
            mesh.layers.set(layer); stage.add(mesh); meshes.push(mesh);
        };
        if (liveVr()) {
            for (const eye of [0, 1]) {
                add(createEyeGeometry(three, { eye, swap, Z: view.Z }), eye + 1);
            }
        } else {
            add(flatGeometry(), 0);
        }
        builds += 1;
        if (video.videoWidth > 0) builtSrc = video.currentSrc || video.src || '';
        feed?.request();
    }
    function teardown(reason) {
        if (stopped) return;
        stopped = true; phase = 'stopped';
        workLoader?.bump();
        switcher?.dispose();
        switcher = null;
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
        infos[0] = infos[1] = null;
        pointers?.dispose(); pointers = null; hover = null;
        similar?.dispose(); similar = null;
        walls?.dispose(); walls = null; wallQueue = null;
        subtitles.dispose();
        ccMenu?.dispose(); ccMenu = null;
        subtitleView?.dispose(); subtitleView = null;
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
                if (deps.webPlay) deps.webPlay(curPath);
                else import('../play-video.js').then(({ playVideo }) => playVideo.call({ showToast: toast }, curPath));
            } });
        }
    }
    const handle = {
        exit: () => end('user'),
        state,
        switchTo(args) {
            if (stopped || !switcher) return false;
            const ok = switcher.switchTo(args);
            if (ok) noticeState.clear(frameNow);
            return ok;
        },
        setSwap(value) { if (!switchIdle()) return; swap = Boolean(value); remember(); build(); },
        setProjection(value) {
            if (!switchIdle()) return;
            if (walls?.openKind() === 'similar') walls.close();
            similar?.cancel(); projection = value; remember(); build();
        },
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
            meshIds() { return meshes.map((m) => m.uuid); },
            wallPose() { return walls?.poseInfo?.() ?? null; },
            trayBtn(id) {
                const L = tray?.layout?.(), b = L?.buttons?.find((x) => x.id === id);
                return b && L ? { x: b.x, y: b.y, w: b.w, h: b.h, sw: L.size.w, sh: L.size.h } : null;
            },
            wallCard(id, index) { return walls?.cardInfo?.(id, index) ?? null; },
            wallCardPoint(id, index) { return walls?.cardInfo?.(id, index)?.center ?? null; },
            subPose() { return subtitleView?.pose() ?? null; },
            ccPoint(id) { return ccMenu?.pointOf(id) ?? null; },
        },
    };
    function subTargetPath() {
        return new URL(parts[partIndex].url, 'http://localhost').searchParams.get('path') ?? curPath;
    }
    function headPose() {
        const position = new three.Vector3(), quaternion = new three.Quaternion();
        (session ? renderer.xr.getCamera() : camera).matrixWorld.decompose(position, quaternion, new three.Vector3());
        return { position, quaternion };
    }
    function headAngles() {
        const { position, quaternion } = headPose();
        const { yaw, pitch } = placeInFront(position, quaternion, { drop: 0, dist: 1 });
        return { position: { x: position.x, y: position.y, z: position.z }, yaw, pitch };
    }
    function placeMesh(mesh, drop, dist, out) {
        const { position, quaternion } = headPose();
        const placed = placeInFront(position, quaternion, { drop, dist });
        mesh.position.set(placed.position.x, placed.position.y, placed.position.z);
        mesh.lookAt(position);
        if (out) {
            out.head.x = position.x; out.head.y = position.y; out.head.z = position.z;
            out.yaw = placed.yaw; out.pitch = placed.pitch;
        }
    }
    function openTray(now, entry = false) {
        if (!tray) return;
        placeMesh(trayMesh, TRAY_DROP_RAD, TRAY_DIST_M, trayAnchor);
        entry ? tray.enter(now) : tray.show(now);
        trayMesh.visible = true;
        walls?.relayout(trayAnchor);
    }
    function applyCenter() {
        stage.position.copy(centerPose.position);
        stage.rotation.set(centerPose.tilt, centerPose.yaw, 0);
    }
    function saveCenter({ x, y, z }, yaw, tilt) {
        centerPose.position = { x, y, z }; centerPose.yaw = yaw; centerPose.tilt = tilt;
        applyCenter();
    }
    function centerFromTray() { saveCenter(trayAnchor.head, trayAnchor.yaw, centerTilt(trayAnchor.pitch)); }
    function centerFromHead() {
        const { position, quaternion } = headPose();
        const pose = recenterPose(position, quaternion);
        saveCenter(pose.position, pose.yaw, pose.tilt);
        if (tray.visible()) openTray(frameNow);
    }
    active = handle;
    // switcher 接手後清掉換段 loading，避免 h.loading 蓋住到期 notice
    const afterHandled = () => { waiting = false; if (phase === 'loading') phase = 'playing'; };
    video.addEventListener('error', () => {
        if (stopped) return;
        if (switcher?.onError()) { afterHandled(); return; }
        end('error');
    });
    video.addEventListener('waiting', () => { waiting = true; });
    video.addEventListener('playing', () => { waiting = false; });
    video.addEventListener('seeked', () => { waiting = false; feed?.onSeeked(); });
    video.addEventListener('canplay', () => { waiting = false; });
    video.addEventListener('loadedmetadata', () => {
        if (stopped) return;
        if (switcher?.onLoadedMetadata()) { afterHandled(); return; }
        if (video.videoWidth === 0) end('error');
        // 與上次 build 同一 src 的排隊 metadata（換片 commit 後）跳過，其餘照建
        else if (sameBuiltSrc(video.currentSrc || video.src || '', builtSrc)) return;
        else build();
    });
    video.addEventListener('loadeddata', () => { if (!switchIdle()) switcher.onLoadedData(); });
    video.addEventListener('ended', () => {
        if (!switchIdle()) return;
        const next = onEnded({ index: partIndex, count: parts.length });
        if (next.action === 'next') {
            playPart(next.index);
        }
        else { gestures?.cancel(); input?.reset(); video.pause(); if (!tray?.visible()) openTray(frameNow); onSummon(); similar?.auto(); }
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
            if (session.visibilityState !== 'visible') {
                switcher?.setPauseIntent(true);
                video.pause();
                gestures?.cancel();
            }
        });
        try {
            phase = 'loading'; three = await loadThree();
            if (stopped) return;
            view = normalizeView(readMemory(storage, 'oa-vr-view'));
            // Quest 2 開抗鋸齒時托盤開著快轉偶發黑色方塊；真機確認關閉後消失，請勿開啟。
            renderer = new three.WebGLRenderer({ antialias: false }); renderer.xr.enabled = true; renderer.xr.setReferenceSpaceType('local');
            applyQuality(renderer.xr);
            renderer.setClearColor?.(0x000000, 1);
            scene = new three.Scene(); camera = new three.PerspectiveCamera(95, 16 / 9, 0.05, 200); stage = new three.Group(); scene.add(stage);
            stage.rotation.order = 'YXZ';
            feed = createFeed({ three, video });
            texture = feed.texture;
            texture.colorSpace = three.SRGBColorSpace;
            workLoader = createWorkLoader({
                getParts: async (p) => {
                    const raw = await get('parts', p);
                    return { ...normalizeParts(raw), number: typeof raw.number === 'string' ? raw.number : '' };
                },
                getKeys: async (p) => get('keyframes', p),
                apply: applyWorkPayload,
            });
            const canvas = doc.createElement('canvas');
            const context = canvas.getContext('2d');
            build();
            // The legacy session fixture supplies a minimal canvas and no XR controllers.
            if (context.clearRect && renderer.xr.getController) {
                uploader = createUploader({ renderer });
                wallQueue = createUploadQueue({ uploader });
                const wallMeasureCtx = doc.createElement('canvas').getContext('2d');
                walls = createWalls({
                    three, scene, queue: wallQueue,
                    loader: createWallLoader({}),
                    makeCanvas: () => doc.createElement('canvas'),
                    measureText: (text, px) => {
                        wallMeasureCtx.font = `${px}px sans-serif`;
                        return wallMeasureCtx.measureText(text).width;
                    },
                });
                similar = createSimilar({
                    fetch: fetcher, now: () => frameNow, getPath: () => curPath,
                    getKey: () => ({ videoId: work.video_id, kind: isVr() ? 'vr' : 'flat' }),
                    openWall: (o) => { ccMenu?.close(); return walls.open('similar', { ...o, anchor: trayAnchor }); },
                    closeWall: () => walls.close(),
                    similarOpen: () => walls.openKind() === 'similar',
                    stillsOpen: () => walls.openKind() === 'stills',
                    switchTo: (a) => handle.switchTo(a),
                    noticeClear: (n) => noticeState.clear(n), noticeFail: (k) => noticeState.fail(k),
                    trayVisible: () => tray.visible(),
                    autoOk: () => video.ended && video.paused && switchIdle() && walls.openKind() !== 'stills',
                    more: (n) => t('showcase.vr_player.similar_more').replace('{n}', String(n)),
                });
                stills = createStills({
                    getWork: () => work, getAnchor: () => trayAnchor,
                    openWall: (n, o) => { ccMenu?.close(); return walls.open(n, o); }, closeWall: () => walls.close(),
                    openKind: () => walls.openKind(), cancelSimilar: () => similar?.cancel(),
                });
                const trayPx = uiTexturePx(TRAY_CANVAS, TRAY_TEX_SCALE);
                const trayCanvas = doc.createElement('canvas'); trayCanvas.width = trayPx.w; trayCanvas.height = trayPx.h;
                const trayContext = trayCanvas.getContext('2d'); trayTexture = new three.CanvasTexture(trayCanvas);
                configureUiTexture(trayTexture, three, { mipmaps: false });
                const trayH = TRAY_WIDTH_M * TRAY_CANVAS.h / TRAY_CANVAS.w;
                trayMesh = new three.Mesh(
                    new three.PlaneGeometry(TRAY_WIDTH_M, trayH),
                    new three.MeshBasicMaterial({ map: trayTexture, transparent: true, depthTest: false }),
                );
                trayMesh.renderOrder = 10; trayMesh.visible = false; scene.add(trayMesh);
                tray = createTray({ ctx: trayContext, Path2D: deps.Path2D ?? globalThis.Path2D, t, scale: TRAY_TEX_SCALE });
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
                subtitleView = createSubtitleView({ three, scene, stage, trayMesh, makeCanvas: () => doc.createElement('canvas'), uploader });
                ccMenu = createCcMenu({
                    three, trayMesh,
                    makeCanvas: () => doc.createElement('canvas'),
                    Path2D: deps.Path2D ?? globalThis.Path2D,
                    uploader,
                    layout: () => tray.layout(),
                    getState: () => subtitles.state(),
                    revision: () => subtitles.revision(),
                    select: (l) => subtitles.select(l),
                    off: () => subtitles.off(),
                    closeWalls: () => walls?.close(),
                    cancelSimilar: () => similar?.cancel(),
                    texts: {
                        off: t('showcase.vr_player.cc_off'),
                        more: (n) => t('showcase.vr_player.cc_more').replace('{n}', String(n)),
                    },
                });
                const seekRaw = target => { video.currentTime = target; feed?.freezeSeek(); };
                const seek = idleOnly(seekRaw);
                const togglePlay = idleOnly(() => {
                    if (video.paused) {
                        if (video.ended) { input?.reset(); seekRaw(0); }
                        video.play().catch(() => {});
                        return true;
                    }
                    video.pause();
                    return false;
                });
                const toggleTray = now => { if (tray.visible()) { gestures.cancel(); tray.hide(); walls?.close(); similar?.cancel(); ccMenu?.close(); } else openTray(now); };
                actions = createActions({
                    zoomReset: idleOnly(() => { zoomApply(resetZoom(view, liveVr())); saveView(); zoomFeedback.touch(frameNow); }),
                    exit: () => handle.exit(),
                    recenter: centerFromTray,
                    toggleSwap: idleOnly(() => handle.setSwap(!swap)),
                    cycleCurve: idleOnly(() => { view.curve = nextCurve(view.curve); build(); saveView(); }),
                    toggleProjection: idleOnly(() => handle.setProjection(liveVr() ? 'flat' : '180')),
                    gotoPart: idleOnly((i) => {
                        if ((i === partIndex && !partBroken()) || i < 0 || i >= parts.length) return;
                        playPart(i);
                    }),
                    pick: idleOnly(() => picker.click()),
                    similar: () => similar?.toggle(),
                    pickSimilar: (i) => similar?.pick(i),
                    stills: () => stills?.toggle(),
                    cc: () => {
                        const m = ccMode(subtitles.state().count);
                        if (m === 'toggle') subtitles.toggle();
                        else if (m === 'menu') ccMenu?.toggle();
                    },
                    ccPick: (id) => ccMenu?.pick(id),
                });
                input = createInput({
                    getCurrent: () => video.currentTime,
                    getDuration: () => video.duration || 0,
                    getKeys: () => keys,
                    seekTo: seek,
                    toggleTray,
                    zoomStep: idleOnly((dir) => { zoomApply(zoomStepView(view, liveVr(), dir)); saveView(); zoomFeedback.touch(frameNow); }),
                    exit: () => handle.exit(),
                });
                pointers = createPointers({ three, scene, mesh: trayMesh, isOpen: () => tray.visible(),
                    hitId: uv => tray.hit(uv), layout: () => tray.layout(),
                    targets: () => (ccMenu?.isOpen() ? ccMenu.targets() : (walls?.targets() ?? [])) });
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
                    hitId: i => pointers.hit(controllers[i].controller)?.id ?? null,
                    dir: i => pointers.pose(i)?.dir ?? null,
                    frac: barFracOf,
                    getView: () => ({ yaw: stage.rotation.y, tilt: stage.rotation.x }),
                    setView: v => { stage.rotation.y = v.yaw; stage.rotation.x = v.tilt; },
                    getCurrent: () => video.currentTime, getDuration: () => video.duration || 0,
                    getKeys: () => keys,
                    seekTo: idleOnly((t) => { input?.reset(); seekRaw(t); }),
                    run: (id, now) => actions.run(id, now),
                    togglePlay: i => { if (opensTrayOnPause(togglePlay(), infos[i]) && !tray.visible()) openTray(frameNow); },
                    canSeek: switchIdle,
                });
                for (let i = 0; i < 2; i++) {
                    const controller = renderer.xr.getController(i);
                    let source = null, selected = false;
                    pointers.add(controller);
                    const listeners = {
                        connected: event => { source = event.data; infos[i] = classifySource(source); input.rearm(i); },
                        disconnected: () => { source = null; infos[i] = null; pointers.forget(controller); gestures.cancel(i); },
                        selectstart: () => { selected = false; gestures.press(i, frameNow); },
                        select: () => { selected = true; },
                        selectend: () => { const released = selected; selected = false; if (released) gestures.release(i, frameNow); else gestures.cancel(i); },
                    };
                    for (const [name, fn] of Object.entries(listeners)) controller.addEventListener(name, fn);
                    scene.add(controller);
                    controllers.push({ controller, listeners, pad: () => source?.gamepad, hand: () => source?.handedness });
                }
                const preflight = createPreflight({ fetch: fetcher });
                switcher = createSwitcher({
                    video,
                    videoUrl,
                    timeoutMs: deps.switchTimeoutMs ?? SWITCH_TIMEOUT_MS,
                    setTimer: (fn, ms) => setTimeout(fn, ms),
                    clearTimer: (id) => clearTimeout(id),
                    closeWalls: () => { walls?.close(); similar?.reset(); ccMenu?.close(); },
                    gesturesCancel: () => gestures?.cancel(),
                    gesturesReset: () => gestures?.reset(),
                    inputReset: () => input?.reset(),
                    build,
                    feedFreeze: () => feed.freeze(),
                    feedUnfreeze: (g) => feed.unfreeze(g),
                    feedReset: () => feed.reset(),
                    onFail: () => { noticeState.fail(); },
                    snapshotFrom: () => ({
                        url: parts[partIndex]?.url ?? videoUrl(curPath),
                        time: video.currentTime,
                        partIndex,
                        duration: video.duration || 0,
                        vr: liveVr(),
                        muted: video.muted,
                    }),
                    applyCommit: (fields) => {
                        workLoader?.bump();
                        curPath = fields.curPath;
                        parts = fields.parts;
                        partIndex = fields.partIndex;
                        keys = fields.keys;
                        swap = fields.swap;
                        projection = fields.projection;
                        memoryKey = fields.memoryKey;
                        waiting = fields.waiting;
                        hudView = fields.hudView;
                        number = fields.number;
                        work = fields.work;
                        syncJustGold();
                        zoomed = fields.zoomed;
                        keyRequest += 1;
                        applyCenter();
                    },
                    prefetchWork: (p, tag) => { workLoader?.prefetch(p, tag); },
                    takePrefetch: (tag) => {
                        const entry = workLoader?.take(tag);
                        if (!entry) return null;
                        const list = Array.isArray(entry.parts) ? entry.parts : [];
                        const partsList = list.length ? list : [{ url: videoUrl(entry.path) }];
                        const mk = videoMemoryKey(entry.path, partsList);
                        return {
                            ...entry,
                            parts: partsList,
                            saved: readMemory(storage, mk),
                            memoryKey: mk,
                        };
                    },
                    loadWork: (p) => loadWork(p),
                    loadKeys: (p) => loadKeys(p),
                    startPreflight: (url, s) => new Promise((resolve) => {
                        preflight.start(url, { seq: s, onResult: (r) => resolve(r.ok) });
                    }),
                });
            }
            await renderer.xr.setSession(session);
            if (stopped) return;
            const syncFrameRate = createFrameRate(session);
            renderer.setAnimationLoop(now => {
                frameNow = now;
                feed.poll();
                syncFrameRate(isVr(), now);
                if (video.readyState >= 2 && phase !== 'playing') {
                    phase = 'playing';
                    if (firstPlay) { firstPlay = false; openTray(now, true); }
                }
                if (input && tray) {
                    loopFrames += 1;
                    if (loopFrames === recenterAt) centerFromHead();
                    hover = pointers.frame(controllers.map(c => padActive(c.pad())));
                    walls?.setHover(pointers.hovered());
                    ccMenu?.setHover(hover);
                    gestures?.frame(now);
                    if (stopped) return;
                    hoverFrac = (hover === 'bar' && gestures?.scrub() == null) ? barFracOf?.(pointers.active()) : null;
                    switcher?.tick();
                    if (stopped) return;
                    const { y } = input.tick({
                        pads: controllers.map((c, i) => { const pad = c.pad(); return pad ? { pad, hand: c.hand(), kind: infos[i]?.kind } : null; }),
                        now,
                        block: !switchIdle(),
                    });
                    const dtMs = lastNow == null ? 0 : now - lastNow; lastNow = now;
                    if (!liveVr() && y !== 0) { zoomApply({ ...view, W: stepZoom(view.W, y, dtMs) }); zoomed = true; zoomFeedback.touch(now); }
                    else if (liveVr() && y !== 0) {
                        zoomApply({ ...view, Z: stepZoomVr(view.Z, y, dtMs) }); zoomed = true; zoomFeedback.touch(now);
                    }
                    else if (zoomed && y === 0) { zoomed = false; saveView(); }
                    if (stopped) return;
                    const hs = input.hudState();
                    if (hs.seekDelta) noticeState.yieldSeek();
                    const kind = noticeState.resolve({ now, pending: !switchIdle() || !!similar?.pending() });
                    const zoom = zoomFeedback.read(view, isVr(), now);
                    const h = hud.draw({
                        seeking: video.seeking || phase !== 'playing' || waiting,
                        trayVisible: tray.visible(), seekDelta: hs.seekDelta, seekTarget: hs.seekTarget,
                        exit: hs.exit, notice: kind, zoomHint: zoom.hint,
                    }, now);
                    hudView = { mode: h.mode, text: h.text };
                    notice = !tray.visible() ? null
                        : kind === 'unplayable' ? t('showcase.vr_player.unplayable')
                        : kind === 'pick_failed' ? t('showcase.vr_player.pick_failed')
                        : kind === 'similar_empty' ? t('showcase.vr_player.similar_empty')
                        : kind === 'similar_failed' ? t('showcase.vr_player.similar_failed')
                        : (kind === 'loading' || h.loading) ? t('showcase.vr_player.loading') : null;
                    if (h.mode != null) placeMesh(hudMesh, HUD_DROP_RAD, HUD_DIST_M);
                    hudMesh.visible = h.mode != null;
                    if (h.redrawn) uploader.upload(hudTexture);
                    tray.tick(now, { playing: !video.paused, pointed: pointers.pointing(), dragging: gestures?.scrub() != null || gestures?.dragging() || hs.seekDelta !== 0, holdOpen: walls?.isOpen() || !!similar?.pending() });
                    for (let i = 0; i < 2; i++) visInfos[i] = controllers[i]?.controller.visible === false ? null : infos[i];
                    activeInfo = pickActiveSource(visInfos, pointers.active());
                    trayMesh.visible = tray.visible();
                    if (tray.visible()) {
                        const swFrom = switcher?.state()?.from;
                        const star = pickButton(work);
                        const subSt = subtitles.state();
                        const s = {
                            input: activeInfo, vr: isVr(), partCount: parts.length, partIndex, zoom: { text: zoom.text, off: zoom.off },
                            current: swFrom ? swFrom.time : video.currentTime,
                            duration: swFrom ? swFrom.duration : video.duration,
                            curve: view.curve, swap,
                            hover, hoverFrac, pressed: gestures?.pressed() ?? null, mark: gestures?.mark() ?? null,
                            scrub: gestures?.scrub() ?? null, seekTarget: hs.seekTarget, title: trayTitle(),
                            notice,
                            features: { star: star.visible, similar: work.video_id != null, stills: stills?.available(), cc: ccMode(subSt.count) !== 'none' }, pickFilled: star.filled,
                            ccOn: subSt.on, ccOpen: !!ccMenu?.isOpen(),
                            wallOpen: walls?.openKind() ?? null,
                        };
                        if (tray.draw(s, now)) uploader.upload(trayTexture);
                    }
                    const sub = readSubSource();
                    ccMenu?.frame({ trayVisible: tray.visible() });
                    subtitleView?.frame({
                        now, enabled: sub.enabled, cue: sub.cue, scale: sub.scale,
                        isVr: isVr(), switchIdle: switchIdle(), phase,
                        hudMode: hudView.mode, wallsOpen: !!walls?.isOpen(),
                        ccOpen: !!ccMenu?.isOpen(), trayVisible: tray.visible(),
                        uploadBlocked: feed.state().frozen || hs.seekDelta !== 0,
                        W: view.W, aspect: video.videoHeight / video.videoWidth,
                        head: isVr() ? headAngles() : null,
                        trayAnchor,
                    });
                    if (stopped) return;
                    walls?.drain(now, feed.state().frozen || hs.seekDelta !== 0);
                }
                feed.flush();
                renderer.render(scene, camera);
            });
            loadWork(curPath);
        } catch { end('load-failed'); }
    }
    start();
    return handle;
}
