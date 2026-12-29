import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.t = (key, params) => (params ? `${key}${JSON.stringify(params)}` : key);

const IMPORTMAP = {
    '@/settings/': 'pages/settings/',
    '@/shared/': 'shared/',
    '@/components/': 'components/',
    '@/search/': 'pages/search/',
    '@/showcase/': 'pages/showcase/',
    '@/scanner/': 'pages/scanner/',
};
const STATIC_JS_ROOT = pathToFileURL(
    path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../') + '/',
).href;

const loaderCode = `
const IMPORTMAP = ${JSON.stringify(IMPORTMAP)};
const STATIC_JS_ROOT = ${JSON.stringify(STATIC_JS_ROOT)};
export async function resolve(specifier, context, nextResolve) {
    for (const [prefix, rel] of Object.entries(IMPORTMAP)) {
        if (specifier.startsWith(prefix)) {
            return nextResolve(STATIC_JS_ROOT + rel + specifier.slice(prefix.length), context);
        }
    }
    if (specifier.startsWith('@/')) {
        return nextResolve(STATIC_JS_ROOT + specifier.slice(2), context);
    }
    return nextResolve(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(loaderCode)}`, import.meta.url);

const { stateConfig } = await import('../state-config.js');
const { stateSecrets } = await import('../state-secrets.js');
const { stateOpenaiGroups } = await import('../state-openai-groups.js');
const { stateProviders } = await import('../state-providers.js');
const { mergeState } = await import('@/shared/merge-state.js');

function minimalConfig() {
    return {
        search: {},
        translate: { enabled: false, provider: 'ollama', ollama: {}, gemini: {}, openai: {} },
        scraper: {
            create_folder: true,
            folder_layers: ['{num}'],
            filename_format: '[{num}][{maker}] {title}',
            nfo_title_format: '[{num}]{title}',
            max_title_length: 80,
            max_filename_length: 200,
            video_extensions: ['.mp4'],
            suffix_keywords: [],
            external_manager: 'off',
            download_sample_images: false,
            strm_path_mappings: {},
        },
        gallery: {
            default_mode: 'image', default_sort: 'date', default_order: 'descending',
            items_per_page: 90, min_size_mb: 0, output_dir: '', output_filename: 'gallery_output.html',
            show_table_list: false, cover_badges: { enabled: false, items: {} },
        },
        showcase: { player: '' },
        general: { default_page: 'search', close_action: 'ask', theme: 'light', server_mode: false },
        ai_services: {},
        metatube: { enabled: false },
        sources: [],
    };
}

function makeState() {
    const toasts = [];
    const state = mergeState(stateConfig(), stateProviders(), stateSecrets(), stateOpenaiGroups());
    state.$dispatch = () => {};
    state.theme = 'light';
    state.formatVariables = [];
    state._loadFormatVariables = async () => {};
    state._loadCoverBadgeRules = async () => {};
    state._loadVideoCount = () => {};
    state.hydrateMetatubeStatus = async () => {};
    state.autoLoadModels = async () => {};
    state.ensureProviderModels = async () => {};
    state.tagsMemoClear = () => {};
    state.showToast = (msg, type) => { toasts.push({ msg, type }); };
    return { state, toasts };
}

function okFetchHandler(counter) {
    return async (url, options = {}) => {
        const method = options.method || 'GET';
        if (url === '/api/config' && method === 'PUT') {
            counter.puts += 1;
            counter.lastBody = JSON.parse(options.body);
            return { ok: true, json: async () => ({ success: true }) };
        }
        if (url === '/api/config' && method === 'DELETE') {
            return { ok: true, json: async () => ({ success: true }) };
        }
        if (url === '/api/config') {
            return { ok: true, json: async () => ({ success: true, data: structuredClone(minimalConfig()) }) };
        }
        if (url === '/api/access/settings') {
            return { ok: true, json: async () => ({ success: true, enabled: false, pin: '', pin_revealed: false, can_edit: true }) };
        }
        return { ok: true, json: async () => ({ success: true }) };
    };
}

test('unread settings never reach PUT', async () => {
    const originalFetch = globalThis.fetch;
    const originalError = console.error;
    const originalRaf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
    console.error = () => {};

    const results = {};
    try {
        // (a) 開頁 GET 丟例外（斷線）
        {
            const { state } = makeState();
            const counter = { puts: 0, lastBody: null };
            globalThis.fetch = async (url) => {
                if (url === '/api/config') throw new Error('offline');
                return { ok: true, json: async () => ({ success: true }) };
            };
            await state.loadConfig();
            globalThis.fetch = okFetchHandler(counter);
            await state.saveConfig();
            results.a = { puts: counter.puts, unreadable: state.configUnreadable };
        }

        // (b) 讀成功後 confirmResetConfig()，重讀回 success:false
        {
            const { state } = makeState();
            const counter = { puts: 0, lastBody: null };
            globalThis.fetch = okFetchHandler(counter);
            await state.loadConfig();
            globalThis.fetch = async (url, options = {}) => {
                const method = options.method || 'GET';
                if (url === '/api/config' && method === 'DELETE') {
                    return { ok: true, json: async () => ({ success: true }) };
                }
                if (url === '/api/config' && method === 'GET') {
                    return { ok: true, json: async () => ({ success: false }) };
                }
                return { ok: true, json: async () => ({ success: true }) };
            };
            await state.confirmResetConfig();
            globalThis.fetch = okFetchHandler(counter);
            await state.saveConfig();
            results.b = { puts: counter.puts, unreadable: state.configUnreadable };
        }

        // (c) GET 還沒回（只卡第一個 GET /api/config，後續立刻回 success）
        {
            const { state } = makeState();
            const counter = { puts: 0, lastBody: null };
            let firstGetSeen = false;
            let resolveFirstStarted;
            let releaseFirst;
            const firstStarted = new Promise((resolve) => { resolveFirstStarted = resolve; });
            const firstHold = new Promise((resolve) => { releaseFirst = resolve; });
            const normalFetch = okFetchHandler(counter);
            globalThis.fetch = async (url, options = {}) => {
                const method = options.method || 'GET';
                if (url === '/api/config' && method === 'GET' && !firstGetSeen) {
                    firstGetSeen = true;
                    resolveFirstStarted();
                    await firstHold;
                    return { ok: true, json: async () => ({ success: true, data: structuredClone(minimalConfig()) }) };
                }
                return normalFetch(url, options);
            };
            const loading = state.loadConfig();
            try {
                await firstStarted;
                await state.saveConfig();
                results.c = { puts: counter.puts };
            } finally {
                releaseFirst();
                await loading;
            }
        }
    } finally {
        globalThis.fetch = originalFetch;
        console.error = originalError;
        globalThis.requestAnimationFrame = originalRaf;
    }

    assert.deepEqual(results, {
        a: { puts: 0, unreadable: true },
        b: { puts: 0, unreadable: true },
        c: { puts: 0 },
    });
});

test('blank length field is not saved and is named', async () => {
    const originalFetch = globalThis.fetch;
    const originalError = console.error;
    const originalRaf = globalThis.requestAnimationFrame;
    globalThis.requestAnimationFrame = (cb) => setTimeout(cb, 0);
    console.error = () => {};

    const results = {};
    try {
        const cases = [
            { name: 'titleNull', field: 'maxTitleLength', badValue: null, okValue: 120, jsonKey: 'max_title_length', labelKey: 'settings.scraper.max_title_length_label' },
            { name: 'filenameEmpty', field: 'maxFilenameLength', badValue: '', okValue: 180, jsonKey: 'max_filename_length', labelKey: 'settings.scraper.max_filename_length_label' },
        ];
        for (const c of cases) {
            const { state, toasts } = makeState();
            const counter = { puts: 0, lastBody: null };
            globalThis.fetch = okFetchHandler(counter);
            await state.loadConfig();
            toasts.length = 0;

            state.form[c.field] = c.badValue;
            await state.saveConfig();
            const badPuts = counter.puts;
            const lastToast = toasts.at(-1)?.msg || '';

            state.form[c.field] = c.okValue;
            await state.saveConfig();
            results[c.name] = {
                badPuts,
                namesField: lastToast.includes(c.labelKey),
                okPuts: counter.puts - badPuts,
                savedValue: counter.lastBody?.scraper?.[c.jsonKey],
            };
        }
    } finally {
        globalThis.fetch = originalFetch;
        console.error = originalError;
        globalThis.requestAnimationFrame = originalRaf;
    }

    assert.deepEqual(results, {
        titleNull: { badPuts: 0, namesField: true, okPuts: 1, savedValue: 120 },
        filenameEmpty: { badPuts: 0, namesField: true, okPuts: 1, savedValue: 180 },
    });
});
