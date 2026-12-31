/**
 * main.js — Showcase ESM 入口（54b-T1b）
 *
 * mergeState 合併 showcase 各 state factory 與 shared state（rescrape／toast），
 * 橋接 window.showcaseState，並在 alpine:init 時以 'showcase' 名稱註冊。
 * 刻意不寫個數——這個數字歷來漂移過兩次（拆分前已是 8 個而此處長期寫「四個」），
 * 權威清單是下面的 mergeState(...) 呼叫本身。
 *
 * 使用 descriptor-preserving mergeState：stateBase 含 $persist getter，
 * plain spread 會丟失 getter descriptor，必須用 Object.defineProperties。
 */

import { stateBase }     from '@/showcase/state-base.js';
import { vrEntryState } from '@/shared/state-vr-entry.js';
import { stateVideos }   from '@/showcase/state-videos.js';
import { stateActress }  from '@/showcase/state-actress.js';
import { stateLightbox } from '@/showcase/state-lightbox.js';
import { statePickTier } from '@/showcase/state-pick-tier.js';
import { stateLightboxMask } from '@/showcase/state-lightbox-mask.js';
import { stateLightboxPicker } from '@/showcase/state-lightbox-picker.js';
import { stateLightboxTags } from '@/showcase/state-lightbox-tags.js';
import { stateLightboxTranslate } from '@/showcase/state-lightbox-translate.js';
import { stateLightboxAiTags } from '@/showcase/state-lightbox-ai-tags.js';
import { stateLightboxVersions } from '@/showcase/state-lightbox-versions.js';
import { stateLightboxPlot } from '@/showcase/state-lightbox-plot.js';
import { lbxStillsState } from '@/shared/state-lbx-stills.js';
import { createStillsLoader } from '@/shared/lbx-stills.js';
import { afterAlpinePatch } from '@/shared/same-beat.js';
import { LIGHTBOX_ROOT_SELECTOR } from '@/shared/lightbox-flow.js';
import { sampleGalleryState } from '@/shared/state-sample-gallery.js';
import { stateLightboxPop } from '@/showcase/state-lightbox-pop.js';
import { stateLightboxFit } from '@/showcase/state-lightbox-fit.js';
import { stateLightboxApFit } from '@/showcase/state-lightbox-apfit.js';
import { stateLightboxAp } from '@/showcase/state-lightbox-ap.js';
import { stateSimilar }  from '@/showcase/state-similar.js';
import { stateDelete }   from '@/showcase/state-delete.js';
import { stateActressEdit } from '@/showcase/state-actress-edit.js';
import { stateActressEditAlias } from '@/showcase/state-actress-edit-alias.js';
import { stateAdvEdit } from '@/showcase/state-adv-edit.js';
import { stateAdvEditData } from '@/showcase/state-adv-edit-data.js';
import { stateHiddenSources } from '@/showcase/state-hidden-sources.js';
import { statePlace } from '@/showcase/state-place.js';
import { stateSearchSheet } from '@/showcase/state-search-sheet.js';
import { stateReturn } from '@/showcase/state-return.js';
import { stateWallMenu } from '@/showcase/state-wall-menu.js';
import { stateWallActions } from '@/showcase/state-wall-actions.js';
import { stateWallSelect } from '@/showcase/state-wall-select.js';
import { stateWallJob } from '@/showcase/state-wall-job.js';
import { stateWallTags } from '@/showcase/state-wall-tags.js';
import { rescrapeState } from '@/shared/state-rescrape.js';
import { frameSearchState } from '@/shared/state-frame-search.js';
import { toastState } from '@/shared/state-toast.js';
import { mergeState } from '@/shared/merge-state.js';
import { recentSearchState } from '@/shared/state-recent-search.js';

window.showcaseState = function() {
    return mergeState(
        stateBase.call(this),
        stateVideos.call(this),
        vrEntryState(),
        recentSearchState({
            getText: (s) => s.search,
            pick: (s, w) => { s.search = w; s.onSearchChange(); },
            isBlocked: (s) => s.showFavoriteActresses,
            foundCount: (s) => s.filteredCount,
        }),
        stateActress.call(this),
        stateLightbox.call(this),
        statePickTier.call(this),
        stateLightboxMask.call(this),
        stateLightboxPicker.call(this),
        stateLightboxTags.call(this),
        stateLightboxTranslate.call(this),
        stateLightboxAiTags.call(this),
        stateLightboxVersions.call(this),
        stateLightboxPlot.call(this),
        sampleGalleryState(),
        lbxStillsState({
            key: s => s.currentLightboxVideo?.path,
            isOpen: s => s.lightboxOpen === true,
            urls: s => s.currentLightboxVideo?.sample_images || [],
            coverUrl: s => s.currentLightboxVideo?.cover_url,
            coverAr: () => window.LbxStillsMotion?.readCoverAr?.(document.querySelector(LIGHTBOX_ROOT_SELECTOR)?.querySelector('.lightbox-content')),
            root: () => document.querySelector(LIGHTBOX_ROOT_SELECTOR)?.querySelector('.lightbox-content'),
            rail: strip => strip.querySelector('.lbx-stills-rail'),
            legacyOpen: (s, urls) => s.openSampleGallery(urls, 0),
            motion: window.LbxStillsMotion?.create({ createStillsLoader, afterAlpinePatch }),
        }),
        stateLightboxPop.call(this),
        stateLightboxFit.call(this),
        stateLightboxApFit.call(this),
        stateLightboxAp.call(this),
        stateSimilar.call(this),
        stateDelete.call(this),
        stateActressEdit.call(this),
        stateActressEditAlias.call(this),
        stateAdvEdit.call(this),
        stateAdvEditData.call(this),
        stateHiddenSources.call(this),
        statePlace.call(this),
        stateSearchSheet.call(this),
        stateReturn.call(this),
        stateWallMenu.call(this),
        stateWallActions.call(this),
        stateWallSelect.call(this),
        stateWallJob.call(this),
        stateWallTags.call(this),
        rescrapeState.call(this),
        frameSearchState.call(this),
        toastState.call(this),
    );
};

document.addEventListener('alpine:init', () => {
    Alpine.data('showcase', window.showcaseState);
});
