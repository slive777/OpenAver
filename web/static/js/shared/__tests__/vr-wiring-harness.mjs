// 真 three ＋ 假 renderer／影片／手把，在 node 跑整個 playInVr
import * as THREE from '../../../vendor/three/three.module.js';
import { playInVr } from '../vr/vr-player.js';

export { THREE, playInVr };
export const settle = (ms = 0) => new Promise((r) => setTimeout(r, ms));
export const vurl = (p) => `/api/gallery/video?path=${encodeURIComponent(p)}`;
const json = (body, status = 200) => ({ ok: status < 300, status, json: async () => body, text: async () => body });
const VTT = 'WEBVTT\n\n00:00:00.000 --> 00:01:00.000\n字幕\n';

export function make({ dims = { default: [5760, 2880] }, parts, stills = [], subtitles = [], similar = [],
    session = {}, seekable = 100, recenterFrames = 2 } = {}) {
    const log = [], uploads = [];
    class Video {
        constructor() { this.style = {}; this.h = {}; this._src = ''; this.paused = true; this.muted = false; this._reset(); }
        _reset() { this.readyState = 0; this.videoWidth = 0; this.videoHeight = 0; this._t = 0; this.duration = NaN; this.ended = false; this.seeking = false; this.error = null; }
        setAttribute() {}
        removeAttribute(n) { if (n === 'src') { this._src = ''; this._reset(); } }
        get src() { return this._src; }
        // HTML 規格：換 src → readyState 0、videoWidth/Height 0、error 清掉
        set src(v) { this._src = v; log.push(['src', v]); this._reset(); this.paused = true; }
        get currentSrc() { return this._src; }
        get currentTime() { return this._t; }
        set currentTime(v) { this._t = v; log.push(['seek', v]); this.ended = false; }
        play() { this.paused = false; if (this.readyState < 3) this.emit('waiting'); return Promise.resolve(); }
        pause() { this.paused = true; }
        load() {}
        remove() {}
        addEventListener(t, f) { (this.h[t] ??= []).push(f); }
        emit(t) { for (const f of this.h[t] ?? []) f(); }
        meta() {
            const path = new URL(this._src, 'http://x').searchParams.get('path');
            [this.videoWidth, this.videoHeight] = dims[path] ?? dims.default;
            this.readyState = 1; this.duration = seekable; this.emit('loadedmetadata');
        }
        // 讀到資訊但沒有畫面（寬度 0）
        metaNoPicture() { this.readyState = 1; this.videoWidth = 0; this.videoHeight = 0; this.emit('loadedmetadata'); }
        data() { this.readyState = 4; this.emit('loadeddata'); this.emit('canplay'); if (!this.paused) this.emit('playing'); }
        fail() { this.error = { code: 4 }; this.emit('error'); }
        finish() { this._t = this.duration; this.ended = true; this.paused = true; this.emit('ended'); }
    }
    let video = null;
    const contexts = [];
    // texts：這張 canvas 上一次清掉之後畫過的字
    const ctx = () => new Proxy({ texts: [], boxes: [] }, {
        get(t, k) {
            if (k in t) return t[k];
            if (k === 'measureText') return (s) => ({ width: String(s).length * 10 });
            if (k === 'clearRect') return () => { t.texts = []; t.boxes = []; };
            if (k === 'fillText') return (s) => { t.texts.push(String(s)); };
            if (k === 'roundRect') return (x, y) => { t.boxes.push([x, y]); };
            return () => {};
        },
        set(t, k, v) { t[k] = v; return true; },
    });
    const document = {
        body: { appendChild(v) { video = v; } },
        createElement: (type) => type === 'canvas'
            ? { width: 0, height: 0, getContext() { if (!this._c) { this._c = ctx(); contexts.push(this._c); } return this._c; } } : new Video(),
    };
    const sess = {
        visibilityState: 'visible', h: {},
        addEventListener(t, f) { this.h[t] = f; },
        async end() {},
        ...session,
    };
    const ctrls = [new THREE.Group(), new THREE.Group()];
    const cam = new THREE.PerspectiveCamera();
    let loop = null;
    class WebGLRenderer {
        constructor() {
            this.xr = {
                enabled: false, setReferenceSpaceType() {},
                setFramebufferScaleFactor: (v) => log.push(['scale', v]),
                setFoveation: (v) => log.push(['foveation', v]),
                setSession: async () => { log.push(['setSession']); },
                getController: (i) => ctrls[i], getCamera: () => cam,
            };
        }
        setClearColor() {}
        setAnimationLoop(f) { loop = f; }
        initTexture(tex) { uploads.push(tex); }
        render() {}
        dispose() {}
        forceContextLoss() {}
    }
    const store = new Map(), exits = [], fetches = [];
    const fetch = async (url) => {
        fetches.push(url);
        const u = new URL(url, 'http://x'), p = u.searchParams.get('path');
        if (u.pathname.endsWith('/parts')) {
            const list = parts?.[p] ?? [p];
            return json({ parts: list.map((x) => ({ url: vurl(x) })), index: Math.max(0, list.indexOf(p)), number: 'N', video_id: 7, user_rating: 0, stills });
        }
        if (u.pathname.endsWith('/keyframes')) return json({ keys: [] });
        if (u.pathname.endsWith('/subtitles')) return json({ subtitles });
        if (u.pathname.endsWith('/subtitle')) return json(VTT);
        if (u.pathname.includes('/similar-covers/')) return json({ results: similar });
        return json({ success: true, results: [{ ok: true }] }, u.pathname.endsWith('/video') ? 206 : 200);
    };
    const deps = {
        document, navigator: { xr: { requestSession: async () => sess } }, fetch,
        localStorage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) },
        t: (k) => k, loadThree: async () => ({ ...THREE, WebGLRenderer }), toast() {}, webPlay() {},
        Path2D: class { addPath() {} }, recenterFrames,
    };
    let now = 0;
    const f = {
        deps, log, store, exits, fetches, ctrls, sess, cam,
        get video() { return video; },
        // 托盤目前畫的字（托盤＝畫過「退出」鈕的那張）
        trayTexts: () => contexts.find((c) => c.texts.includes('showcase.vr_player.leave'))?.texts ?? [],
        trayUploads: () => uploads.filter((t) => t?.image?._c?.texts?.includes('showcase.vr_player.leave')).length,
        // 沒被指著、沒被按的鈕，只有亮著時鈕的範圍內才畫得到色塊
        lit(id) {
            const b = f.h.probe.trayBtn(id), c = contexts.find((x) => x.texts.includes('showcase.vr_player.leave'));
            return c.boxes.some(([x, y]) => x >= b.x && x < b.x + b.w && y >= b.y && y < b.y + b.h);
        },
        frame(n = 1, dt = 14) { for (let i = 0; i < n; i++) { now += dt; loop?.(now); } },
        connect(i = 1, hand = 'right') {
            const gp = { mapping: 'xr-standard', buttons: Array.from({ length: 7 }, () => ({ pressed: false, value: 0 })), axes: [0, 0, 0, 0] };
            ctrls[i].visible = true;
            ctrls[i].dispatchEvent({ type: 'connected', data: { handedness: hand, profiles: ['oculus-touch-v3'], gamepad: gp } });
            return gp;
        },
        aim(pt, i = 1) {
            const c = ctrls[i];
            c.quaternion.setFromUnitVectors(new THREE.Vector3(0, 0, -1), new THREE.Vector3(pt.x, pt.y, pt.z).normalize());
            c.updateMatrixWorld(true);
        },
        // 頭與兩支手把一起移到 pos（不給就留在原地）
        head(pitchDeg, yawDeg = 0, pos) {
            if (pos) { cam.position.set(...pos); for (const c of ctrls) { c.position.set(...pos); c.updateMatrixWorld(true); } }
            cam.quaternion.setFromEuler(new THREE.Euler(pitchDeg * Math.PI / 180, yawDeg * Math.PI / 180, 0, 'YXZ'));
            cam.updateMatrixWorld(true);
        },
        click(i = 1) { for (const type of ['selectstart', 'select', 'selectend']) ctrls[i].dispatchEvent({ type }); },
    };
    return f;
}

/** 進到「片子在播、托盤開著、右手把連上」的狀態 */
export async function boot(options = {}, path = '/v1') {
    const f = make(options);
    if (options.headYaw || options.headPos) f.head(0, options.headYaw ?? 0, options.headPos);
    if (options.view) f.store.set('oa-vr-view', JSON.stringify(options.view));
    const h = playInVr({ path, onExit: (x) => f.exits.push(x) }, f.deps);
    f.video.meta(); f.video.data(); await settle(2);
    const gp = f.connect(1);
    f.frame(5); await settle(2); f.frame(3);
    Object.assign(f, {
        h, gp,
        press(id) { f.aim(new THREE.Vector3().copy(h.probe.trayPoint(id)).sub(f.ctrls[1].position)); f.frame(2); f.click(); f.frame(2); },
        // 朝托盤的反方向按住、水平轉一段再放開（一定點在畫面上）
        drag(angle = 0.5) {
            const from = new THREE.Vector3().copy(h.probe.trayPose().center).sub(f.ctrls[1].position).negate();
            f.aim(from); f.frame(2);
            f.ctrls[1].dispatchEvent({ type: 'selectstart' });
            f.aim(from.clone().applyAxisAngle(new THREE.Vector3(0, 1, 0), angle)); f.frame(3);
            f.ctrls[1].dispatchEvent({ type: 'select' }); f.ctrls[1].dispatchEvent({ type: 'selectend' });
        },
        button(k, pad = gp) { pad.buttons[k].pressed = true; f.frame(2); pad.buttons[k].pressed = false; f.frame(2); },
        async load() { f.video.meta(); f.video.data(); await settle(2); f.frame(3); await settle(2); f.frame(3); },
    });
    return f;
}
