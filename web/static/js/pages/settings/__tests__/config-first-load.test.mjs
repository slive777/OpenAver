import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.t = (key) => key;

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

function makeFakeThis() {
    return {
        ...stateConfig(),
        $dispatch() {},
        ...stateProviders(),
        ...stateSecrets(),
        ...stateOpenaiGroups(),
        serverMode: true,
        accessAuthPin: '1234',
        accessAuthSaving: false,
        _loadFormatVariables: async () => {},
        _loadCoverBadgeRules: async () => {},
        _loadVideoCount: () => {},
        hydrateMetatubeStatus: async () => {},
        loadOllamaModels: () => {},
    };
}

test('config-first-load becomes ready after fetch rejects', async () => {
    const fakeThis = makeFakeThis();
    const originalFetch = globalThis.fetch;
    const originalError = console.error;
    globalThis.fetch = async () => { throw new Error('offline'); };
    console.error = () => {};
    try {
        await fakeThis.loadConfig.call(fakeThis);
        assert.equal(fakeThis.configFirstLoadDone, true);
    } finally {
        globalThis.fetch = originalFetch;
        console.error = originalError;
    }
});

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
        metatube: { enabled: false },
        sources: [],
    };
}


test('loadConfig preserves a successful server-mode change during access fetch', async () => {
    const fakeThis = makeFakeThis();
    fakeThis.configFirstLoadDone = true;
    fakeThis.serverMode = false;
    fakeThis.autoLoadModels = async () => {};
    fakeThis.ensureProviderModels = async () => {};
    const originalFetch = globalThis.fetch;
    const originalError = console.error;
    let releaseAccess;
    let accessStarted;
    const accessReached = new Promise((resolve) => { accessStarted = resolve; });
    const accessWait = new Promise((resolve) => { releaseAccess = resolve; });
    let holdAccess = true;
    globalThis.fetch = async (url) => {
        if (url === '/api/config') return { json: async () => ({ success: true, data: minimalConfig() }) };
        if (url === '/api/access/settings') {
            if (holdAccess) { accessStarted(); await accessWait; }
            return { json: async () => ({ success: true, enabled: false, pin: '', pin_revealed: false, can_edit: true }) };
        }
        if (url === '/api/config/general/server_mode') {
            return { json: async () => ({ success: true, lan_port: 9123, lan_ip: '127.0.0.1', public_exposure: true }) };
        }
        throw new Error(`Unexpected URL: ${url}`);
    };
    console.error = () => {};
    try {
        const loading = fakeThis.loadConfig.call(fakeThis);
        await Promise.race([accessReached, loading.then(() => { throw new Error('loadConfig completed before access request'); })]);
        await fakeThis.setServerMode(true);
        releaseAccess();
        await loading;
        assert.equal(fakeThis.serverMode, true, 'server mode must retain the successful change');
        assert.equal(fakeThis.lanPort === 9123, true);
        assert.equal(fakeThis.lanIp === '127.0.0.1', true);
        assert.equal(fakeThis.publicExposure, true);
        holdAccess = false;
        await fakeThis.loadConfig.call(fakeThis);
        assert.equal(fakeThis.serverMode, false, 'later load must accept its own configuration');
        assert.equal(fakeThis.lanPort === null, true);
        assert.equal(fakeThis.publicExposure, false);
    } finally {
        releaseAccess();
        globalThis.fetch = originalFetch;
        console.error = originalError;
    }
});
