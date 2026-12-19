import { detectVrSupport } from '@/shared/vr/vr-capability.js';
import { playVideo } from '@/shared/play-video.js';
import { normalizePillValue } from '@/shared/pill-filter.js';
import { captureDiag } from '@/shared/vr/vr-diag.js';

try {
  captureDiag(globalThis.location?.search ?? '', globalThis.localStorage);
} catch { /* node / missing location */ }

export function vrEntryState(deps = {}) {
  const env = deps.env ?? { location: window.location, xr: navigator.xr, isSecure: window.isSecureContext, pywebview: window.pywebview };
  const detect = deps.detect ?? detectVrSupport;
  const loadPlayer = deps.loadPlayer ?? (() => import('@/shared/vr/vr-player.js'));
  const loadThree = deps.loadThree ?? (() => import('/static/vendor/three/three.module.js'));
  let player = null;
  return {
    _vrBusy: false,
    _vrLoaded: false,
    vrReady() { return this._vrLoaded; },
    vrActive() { return this.pills.some(p => p.dim === 'keyword' && normalizePillValue(p.value) === 'vr'); },
    async vrDetect() {
      try {
        if (!await detect({ location: env.location, xr: env.pywebview ? undefined : env.xr, isSecure: env.isSecure })) return;
        const [module] = await Promise.all([loadPlayer(), loadThree()]);
        player = module;
        this._vrLoaded = true;
      } catch { player = null; this._vrLoaded = false; }
    },
    vrToggleKeyword() {
      const pill = this.pills.find(p => p.dim === 'keyword' && normalizePillValue(p.value) === 'vr');
      if (pill) this.removePill('keyword', pill.value);
      else {
      this.addPill('keyword', 'VR');
      }
    },
    vrPlay(path) {
      if (this._vrBusy || !player) return;
      this._vrBusy = true;
      return player.playInVr({
        path,
        onExit: () => { this._vrBusy = false; },
        onPick: (p) => this.applyVrPick?.(p),
      }, { webPlay: p => playVideo.call(this, p) });
    },
  };
}
