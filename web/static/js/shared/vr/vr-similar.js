// 相似片牆狀態機（取資料／快取／在飛／點選／自動出牆）
import { PICK_GOLD_STAR } from './vr-tray.js';
import { normalizeSimilar } from './vr-work.js';

// 深色 --pick-bronze-star oklch(0.72 0.13 52)、--pick-silver-star oklch(0.87 0.07 235)、
// --pick-gold-star oklch(0.88 0.14 78)（12-pick-tier.css；L/C/H→OKLab→線性 RGB→gamma）
export const STAR_COLORS = {
    bronze: '#e48b53',
    silver: '#a8dcfc',
    gold: PICK_GOLD_STAR,
};

export function createSimilar(deps) {
    let epoch = 0, ticket = 0, shown = [];
    let inflight = null; // { source, epoch, ticket, key }
    const cache = new Map();
    const overrides = new Map();

    const keyOf = (k) => `${k.videoId}\0${k.kind}`;
    const pending = () => inflight != null;

    function applyOverrides(list) {
        return list.map((it) => {
            const v = overrides.get(it.path);
            return v == null ? it : { ...it, userRating: v };
        });
    }

    function openItems(list, kind) {
        shown = applyOverrides(list);
        deps.openWall({ items: shown, kind, starColors: STAR_COLORS, more: deps.more });
    }

    function cancel() {
        ticket += 1;
        inflight = null;
    }

    function reset() {
        epoch += 1;
        ticket += 1;
        inflight = null;
        cache.clear();
        shown = [];
    }

    async function finish(req, res) {
        // 先讀完 body 再比 epoch／ticket：headers 已到、json 未完時 cancel／reset／開劇照
        // 仍會被舊結果蓋牆；inflight 也延到讀完後、且只清自己的，pending() 才蓋得到讀取中。
        let list = null, failKind = null;
        try {
            if (!res || !res.ok) failKind = 'similar_failed';
            else {
                const raw = await res.json();
                list = normalizeSimilar(raw).items;
                if (!list.length) failKind = 'similar_empty';
            }
        } catch {
            failKind = 'similar_failed';
            list = null;
        }
        if (inflight === req) inflight = null;
        if (req.epoch !== epoch) return;
        if (list && list.length) cache.set(req.key, list);
        if (req.ticket !== ticket) return;
        if (!deps.trayVisible()) return;
        if (req.source === 'auto' && !deps.autoOk()) return;
        if (list && list.length) {
            openItems(list, req.kind);
            return;
        }
        if (req.source === 'manual' && failKind) deps.noticeFail(failKind);
    }

    function request(source) {
        const k = deps.getKey();
        if (k.videoId == null) return false;
        const key = keyOf(k);
        const hit = cache.get(key);
        if (hit) {
            if (source === 'auto' && !deps.autoOk()) return false;
            openItems(hit, k.kind);
            return true;
        }
        if (source === 'manual') deps.noticeClear(deps.now());
        const req = { source, epoch, ticket, key, kind: k.kind };
        inflight = req;
        Promise.resolve(deps.fetch(
            `/api/similar-covers/${k.videoId}?limit=12&kind=${encodeURIComponent(k.kind)}`,
        )).then((res) => finish(req, res), () => finish(req, null));
        return true;
    }

    function toggle() {
        if (deps.similarOpen()) {
            deps.closeWall();
            if (inflight) cancel();
            return;
        }
        if (inflight) {
            if (inflight.source === 'manual') { cancel(); return; }
            inflight.source = 'manual';
            return;
        }
        request('manual');
    }

    function auto() {
        if (deps.similarOpen()) return false;
        if (deps.stillsOpen()) return false;
        if (inflight) return false;
        if (deps.getKey().videoId == null) return false;
        return request('auto');
    }

    function pick(i) {
        const item = shown[i];
        if (!item) return false;
        const k = deps.getKey();
        if (item.videoId === k.videoId || item.path === deps.getPath()) return false;
        deps.switchTo({ path: item.path });
        return true;
    }

    function syncRating({ path, value, affected_paths }) {
        if (typeof path === 'string') overrides.set(path, value);
        if (Array.isArray(affected_paths)) affected_paths.forEach((p) => overrides.set(p, value));
    }

    return {
        toggle, auto, pick, cancel, reset,
        dispose: reset, pending, syncRating,
    };
}
