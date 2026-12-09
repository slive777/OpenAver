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
