import { pickTierName as tierNameOf, pickTierRank as tierRankOf } from '@/shared/pick-tier.js';
import { _allVideos } from '@/showcase/state-base.js';
import { versionsOf, sameWork, writeWorkFields } from '@/showcase/work-versions.js';

export function statePickTier() {
    return {
        pickTierName(rating) {
            return tierNameOf(rating);
        },
        pickStarAria(rating) {
            var rank = tierRankOf(rating);
            if (rank === 0) return window.t('showcase.pick.add_aria');
            if (rank === 1) return window.t('showcase.pick.remove_aria');
            if (rank === 3) return window.t('showcase.pick.next_aria', { tier: window.t('showcase.pick.tier.gold'), next: window.t('showcase.pick.tier.silver') });
            return window.t('showcase.pick.next_aria', { tier: window.t('showcase.pick.tier.silver'), next: window.t('showcase.pick.tier.bronze') });
        },
        applyPickToWall(paths, value) {
            if (!Array.isArray(paths) || paths.length === 0) return false;
            var matches = (w) => paths.some((p) => sameWork(w, { path: p }));
            var targets = _allVideos.filter(matches);
            if (this.currentLightboxVideo && matches(this.currentLightboxVideo)) {
                targets.push(this.currentLightboxVideo);
            }
            if (targets.length === 0) return false;
            targets.forEach((w) => {
                writeWorkFields(versionsOf(w).slice(), { user_rating: value }, this.paginatedVideos, this.currentLightboxVideo);
            });
            this._msSyncPicked?.(); // 233b-T8 星變了重算動作列的字
            return true;
        },
        applyVrPick({ path, value, affected_paths }) {
            var paths = [path].concat(Array.isArray(affected_paths) ? affected_paths : []);
            if (!this.applyPickToWall(paths, value)) return;
            if (!this.lightboxOpen && !this._pickHasInFlight() && this._pickFilterStale()) this.applyFilterAndSort();
        },
    };
}
