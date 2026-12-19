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
        applyVrPick({ path, value }) {
            var work = _allVideos.find((w) => sameWork(w, { path }));
            if (!work && this.currentLightboxVideo && sameWork(this.currentLightboxVideo, { path })) {
                work = this.currentLightboxVideo;
            }
            if (!work) return;
            var dicts = versionsOf(work).slice();
            writeWorkFields(dicts, { user_rating: value }, this.paginatedVideos, this.currentLightboxVideo);
            if (!this.lightboxOpen && !this._pickHasInFlight() && this._pickFilterStale()) this.applyFilterAndSort();
        },
    };
}
