import { detectProjection } from './vr-projection.js';
import { onEnded } from './vr-playlist.js';

let active = null;
const videoUrl = path => `/api/gallery/video?path=${encodeURIComponent(path)}`;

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
    Object.assign(video.style, { position: 'fixed', inset: '0', width: '100%', height: '100%', background: 'black', objectFit: 'contain', zIndex: '9999' });
    doc.body.appendChild(video);
    const playPromise = video.play();
    let request;
    try { request = nav.xr.requestSession('immersive-vr', { optionalFeatures: ['local-floor', 'hand-tracking'] }); }
    catch (error) { request = Promise.reject(error); }
    const loadThree = deps.loadThree ?? (() => import('/static/vendor/three/three.module.js'));

    let session = null, renderer = null, texture = null, stage = null, scene = null, camera = null, loading = null, loadingTexture = null;
    let meshes = [], stopped = false, phase = 'entering', parts = [{ url: videoUrl(path) }], partIndex = 0, keys = [], swap = false, projection = null, three = null;
    let view = { curve: 2, W: 10 / 3, d: 3 };
    let memoryKey = '';
    const state = () => ({ phase, partIndex, partCount: parts.length, swap, projection, keys });
    function remember() {
        if (!memoryKey) return;
        try { storage.setItem(memoryKey, JSON.stringify({ swap, projection })); } catch { /* storage unavailable */ }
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
            if (radius) for (let i = 0; i < positions.count; i++) { const angle = positions.getX(i) / radius; positions.setX(i, radius * Math.sin(angle)); positions.setZ(i, radius - radius * Math.cos(angle)); }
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
        if (renderer) { renderer.setAnimationLoop(null); renderer.dispose(); }
        if (stage) clearMeshes();
        texture?.dispose();
        if (loading) { loading.geometry.dispose(); loading.material.dispose(); }
        loadingTexture?.dispose();
        const oldSession = session; session = null;
        if (oldSession && reason !== 'session-end') Promise.resolve(oldSession.end()).catch(() => {});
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
    const handle = { exit: () => end('user'), state, setSwap(value) { swap = Boolean(value); remember(); build(); }, setProjection(value) { projection = value; remember(); build(); } };
    active = handle;
    video.addEventListener('error', () => end('error'));
    video.addEventListener('loadedmetadata', build);
    video.addEventListener('ended', () => {
        const next = onEnded({ index: partIndex, count: parts.length });
        if (next.action === 'next') { partIndex = next.index; phase = 'loading'; video.src = parts[partIndex].url; video.play().catch(() => {}); }
        else { video.pause(); onSummon(); }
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
            const get = async (endpoint, fallback) => {
                try { const response = await fetcher(`/api/gallery/video/${endpoint}?path=${encodeURIComponent(path)}`); if (!response.ok) return fallback; return await response.json(); } catch { return fallback; }
            };
            const [partData, keyData] = await Promise.all([get('parts', {}), get('keyframes', {})]);
            if (stopped) return;
            if (Array.isArray(partData.parts) && partData.parts.length) { parts = partData.parts; partIndex = partData.index ?? 0; }
            if (Array.isArray(keyData.keys)) keys = keyData.keys;
            let hash = 2166136261;
            const firstPath = new URL(parts[0].url, 'http://localhost').searchParams.get('path') ?? path;
            for (const char of firstPath) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619);
            memoryKey = `oa-vr-video-${hash >>> 0}`;
            try { view = { ...view, ...JSON.parse(storage.getItem('oa-vr-view') || '{}') }; const saved = JSON.parse(storage.getItem(memoryKey) || '{}'); swap = Boolean(saved.swap); projection = saved.projection ?? null; } catch { /* storage unavailable */ }
            renderer = new three.WebGLRenderer({ antialias: true }); renderer.xr.enabled = true; renderer.xr.setReferenceSpaceType('local');
            scene = new three.Scene(); camera = new three.PerspectiveCamera(95, 16 / 9, 0.05, 200); stage = new three.Group(); scene.add(stage);
            texture = new three.VideoTexture(video); texture.colorSpace = three.SRGBColorSpace;
            const canvas = doc.createElement('canvas'); canvas.width = 640; canvas.height = 110;
            const context = canvas.getContext('2d'); context.fillStyle = 'white'; context.font = '48px sans-serif'; context.textAlign = 'center'; context.fillText(t('showcase.vr_player.loading'), 320, 70);
            loadingTexture = new three.CanvasTexture(canvas);
            loading = new three.Mesh(new three.PlaneGeometry(0.64, 0.11), new three.MeshBasicMaterial({ map: loadingTexture, transparent: true, depthTest: false }));
            loading.position.z = -1.4; scene.add(loading); build();
            await renderer.xr.setSession(session);
            if (stopped) return;
            renderer.setAnimationLoop(() => { if (video.readyState >= 2) { texture.needsUpdate = true; loading.visible = false; phase = 'playing'; } renderer.render(scene, camera); });
        } catch { end('load-failed'); }
    }
    start();
    return handle;
}
