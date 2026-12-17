import { stateConfig }       from '@/settings/state-config.js';
import { stateProviders }    from '@/settings/state-providers.js';
import { stateSecrets } from '@/settings/state-secrets.js';
import { stateOpenaiGroups } from '@/settings/state-openai-groups.js';
import { stateOpenaiGroupView } from '@/settings/state-openai-group-view.js';
import { stateUI }           from '@/settings/state-ui.js';
import { stateSourceProbe }  from '@/settings/state-source-probe.js';
import { customSources }     from '@/settings/state-custom-sources.js';
import { settingsTabs }      from '@/settings/settings-tabs.js';
import { aiServicesCard }    from '@/settings/ai-services-card.js';
import { aiSimilarPanel }    from '@/settings/ai-similar-panel.js';
import { aiFacesPanel }      from '@/settings/ai-faces-panel.js';
import { aiTagsPanel }       from '@/settings/ai-tags-panel.js';
import { javdbLogin } from '@/settings/javdb-login.js';
import { settingsVrMode } from '@/settings/state-vr-mode.js';
import { launcherEntry } from '@/settings/launcher-entry.js';
import { mediaProbeReopen }  from '@/settings/media-probe-reopen.js';
import { browseDirState }    from '@/shared/state-browse-dir.js';
import { toastState }        from '@/shared/state-toast.js';
import { mergeState }        from '@/shared/merge-state.js';

document.addEventListener('alpine:init', () => {
    Alpine.data('settings', () => mergeState(
        stateConfig(),
        stateProviders(),
        stateSecrets(),
        stateOpenaiGroups(),
        stateOpenaiGroupView(),
        stateUI(),
        stateSourceProbe(),
        browseDirState(),
        toastState(),
    ));
    // 190a-T1: 設定頁五分頁外殼（不進 mergeState）
    Alpine.data('settingsTabs', settingsTabs);
    // 165-T9: 自訂來源是獨立元件（不進 mergeState）
    Alpine.data('customSources', customSources);
    // 186-T2: AI 功能卡分頁殼（不進 mergeState）
    Alpine.data('aiServicesCard', aiServicesCard);
    // 186-T6: 圖片相似分頁（不進 mergeState）
    Alpine.data('aiSimilarPanel', aiSimilarPanel);
    // 187a-T5: 人臉分頁（不進 mergeState）
    Alpine.data('aiFacesPanel', aiFacesPanel);
    // 188c-T8b: AI 標籤分頁（不進 mergeState）
    Alpine.data('aiTagsPanel', aiTagsPanel);
    // 198a-T5: 影片資訊讀取提醒重開列（不進 mergeState）
    Alpine.data('mediaProbeReopen', mediaProbeReopen);
    Alpine.data('javdbLogin', javdbLogin);
    Alpine.data('launcherEntry', launcherEntry);
    // VR 設定獨立維護狀態，不合併至父元件。
    Alpine.data('settingsVrMode', settingsVrMode);
});
