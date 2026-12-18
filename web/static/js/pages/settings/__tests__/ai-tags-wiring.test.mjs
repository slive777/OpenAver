// TASK-188c-T8a：AI 標籤 form 三欄／載入儲存／自動抓取接線
//
// state-config.js 匯入瀏覽器 importmap 別名 `@/settings/...`（base.html 把
// `@/settings/` 指到 `/static/js/pages/settings/`）。既有 alias-loader.mjs 只做
// `@/` → `web/static/js/` 字首轉譯，對 `@/settings/` 會解成錯誤路徑；此檔自帶
// 與 importmap 對齊的 resolve hook（與 nfo-title-format-wiring.test.mjs 同形）。

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { register } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';

globalThis.window = globalThis;
globalThis.t = (key, _params) => key;
globalThis.document = {
  documentElement: { getAttribute: () => 'light' },
  createElement: () => ({
    className: '',
    contentEditable: 'true',
    spellcheck: false,
    dataset: {},
    childNodes: [],
    children: [],
    appendChild() {},
    setAttribute() {},
    addEventListener() {},
    removeEventListener() {},
  }),
  createTextNode: (t) => ({ nodeType: 3, textContent: t }),
  createDocumentFragment: () => ({
    nodeType: 11,
    childNodes: [],
    lastChild: null,
    appendChild() {},
  }),
};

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
const { aiTagsPanel } = await import('../ai-tags-panel.js');
const { mergeState } = await import('@/shared/merge-state.js');

const FORMAT_VARS = [
  { name: '{num}', folder_ok: true },
  { name: '{title}', folder_ok: true },
  { name: '{actor}', folder_ok: true },
  { name: '{actors}', folder_ok: true },
  { name: '{maker}', folder_ok: true },
  { name: '{date}', folder_ok: true },
  { name: '{year}', folder_ok: true },
  { name: '{month}', folder_ok: true },
  { name: '{day}', folder_ok: true },
  { name: '{suffix}', folder_ok: false },
];

function makeFakeThis() {
  const toasts = [];
  const fake = mergeState(stateConfig(), stateProviders(), stateSecrets(), stateOpenaiGroups());
  fake.$dispatch = () => {};
  fake.formatVariables = FORMAT_VARS.map((v) => ({ ...v }));
  fake.showToast = (msg, type) => toasts.push({ msg, type });
  fake._toasts = toasts;
  fake._loadFormatVariables = async () => {};
  fake._loadCoverBadgeRules = async () => {};
  fake._loadVideoCount = () => {};
  fake.hydrateMetatubeStatus = async () => {};
  return fake;
}

function minimalConfig(overrides = {}) {
  const { scraper: scraperOv, ...rest } = overrides;
  return {
    search: { favorite_folder: '', proxy_url: '' },
    thumbnail_cache_enabled: false,
    translate: {
      enabled: false,
      provider: 'ollama',
      ollama: { url: 'http://localhost:11434', model: '' },
      gemini: {},
      openai: {},
    },
    scraper: {
      create_folder: true,
      folder_layers: ['{num}'],
      filename_format: '[{num}][{maker}] {title}',
      nfo_title_format: '[{num}]{title}',
      max_title_length: 80,
      max_filename_length: 200,
      video_extensions: ['.mp4'],
      suffix_keywords: ['-cd1'],
      external_manager: 'off',
      download_sample_images: false,
      strm_path_mappings: {},
      ...(scraperOv || {}),
    },
    gallery: {
      default_mode: 'image',
      default_sort: 'date',
      default_order: 'descending',
      items_per_page: 90,
      min_size_mb: 0,
      output_dir: '',
      output_filename: 'gallery_output.html',
      show_table_list: false,
      cover_badges: { enabled: false, items: {} },
    },
    showcase: { player: '' },
    general: { default_page: 'search', close_action: 'ask', theme: 'light' },
    metatube: { enabled: false },
    sources: [],
    ...rest,
  };
}

/** Poll until pred(); throw on timeout so the test fails (never soft-pass). */
async function waitUntil(pred, label, ms = 2000) {
  const start = Date.now();
  while (Date.now() - start < ms) {
    if (pred()) return;
    await new Promise((r) => setTimeout(r, 10));
  }
  throw new Error(`timeout waiting for ${label}`);
}

function claudeModelsFetch() {
  return {
    json: async () => ({
      success: true,
      models: ['claude-sonnet-5', 'claude-haiku-9-9'],
      latest_haiku: 'claude-haiku-9-9',
      default_model: 'claude-sonnet-5',
    }),
  };
}

async function assertClaudeEmptyModelPreselect(translateProvider) {
  const fakeThis = makeFakeThis();
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/claude/models')) return claudeModelsFetch();
    if (u.includes('/api/config') && opts && opts.method === 'PUT') {
      return { json: async () => ({ success: true }) };
    }
    if (u.includes('/api/config')) {
      return {
        json: async () => ({
          success: true,
          data: minimalConfig({
            translate: {
              enabled: false,
              provider: translateProvider,
              ollama: { url: 'http://localhost:11434', model: '' },
              gemini: {},
              openai: {},
              claude: { api_key: 'k' },
            },
            ai_services: {
              tags: { enabled: true, provider: 'claude', model: '' },
            },
          }),
        }),
      };
    }
    return { json: async () => ({ success: true, data: {} }) };
  };

  await fakeThis.loadConfig.call(fakeThis);
  await waitUntil(
    () => typeof fakeThis.form.aiTagsModel === 'string' && fakeThis.form.aiTagsModel !== '',
    `aiTagsModel preselect (translate=${translateProvider})`,
  );
  await new Promise((r) => setTimeout(r, 0));

  // 已存 model 空 → 預選不進磁碟；畫面應顯示未儲存，引導按一次儲存
  assert.equal(fakeThis.form.aiTagsModel, 'claude-haiku-9-9');
  assert.equal(fakeThis.isDirty, true);
}

test('tags_load_claude_preselect', async () => {
  // tags-only：翻譯 gemini、tags claude、已存 model 空 → 預選 haiku 且 isDirty
  await assertClaudeEmptyModelPreselect('gemini');

  // 同家：翻譯與 tags 都是 claude、已存 model 空 → 同樣預選且 isDirty
  await assertClaudeEmptyModelPreselect('claude');

  // 已存 model 非空 → 不預選、不弄髒
  const fakeThis = makeFakeThis();
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/claude/models')) return claudeModelsFetch();
    if (u.includes('/api/config') && opts && opts.method === 'PUT') {
      return { json: async () => ({ success: true }) };
    }
    if (u.includes('/api/config')) {
      return {
        json: async () => ({
          success: true,
          data: minimalConfig({
            translate: {
              enabled: false,
              provider: 'gemini',
              ollama: { url: 'http://localhost:11434', model: '' },
              gemini: {},
              openai: {},
              claude: { api_key: 'k' },
            },
            ai_services: {
              tags: { enabled: true, provider: 'claude', model: 'claude-x' },
            },
          }),
        }),
      };
    }
    return { json: async () => ({ success: true, data: {} }) };
  };

  await fakeThis.loadConfig.call(fakeThis);
  // 等清單抓完（seed 1 → 抓回 2），確認非空 model 不被改
  await waitUntil(
    () => Array.isArray(fakeThis.claudeModels) && fakeThis.claudeModels.length > 1,
    'claude models fetched',
  );
  await new Promise((r) => setTimeout(r, 0));

  assert.equal(fakeThis.form.aiTagsModel, 'claude-x');
  assert.equal(fakeThis.isDirty, false);
  fakeThis.form.aiTagsModel = 'y';
  assert.equal(fakeThis.isDirty, true);
});

test('tags_load_ollama_untouched', async () => {
  const fakeThis = makeFakeThis();
  const ollamaList = ['llava', 'm2'];
  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/ollama/models')) {
      return {
        json: async () => ({ success: true, models: ollamaList }),
      };
    }
    if (u.includes('/api/config') && opts && opts.method === 'PUT') {
      return { json: async () => ({ success: true }) };
    }
    if (u.includes('/api/config')) {
      return {
        json: async () => ({
          success: true,
          data: minimalConfig({
            translate: {
              enabled: false,
              provider: 'gemini',
              ollama: { url: 'http://localhost:11434', model: '' },
              gemini: {},
              openai: {},
            },
            ai_services: {
              tags: { enabled: true, provider: 'ollama', model: '' },
            },
          }),
        }),
      };
    }
    return { json: async () => ({ success: true, data: {} }) };
  };

  await fakeThis.loadConfig.call(fakeThis);
  await waitUntil(
    () => typeof fakeThis.form.aiTagsModel === 'string' && fakeThis.form.aiTagsModel !== '',
    'aiTagsModel preselect',
  );
  await new Promise((r) => setTimeout(r, 0));

  assert.equal(fakeThis.form.ollamaModel, '');
  assert.deepEqual(fakeThis.ollamaModels, ollamaList);
  // 已存 tags model 空 → 預選後應 dirty（引導儲存）；翻譯 ollamaModel 仍不被改
  assert.equal(fakeThis.isDirty, true);
});

test('tags_switch_to_ollama_ignores_translate_seed', async () => {
  const originalFetch = globalThis.fetch;
  try {
    for (const succeeds of [true, false]) {
      const vm = makeFakeThis();
      globalThis.fetch = async (url) => {
        if (String(url).includes('/api/config')) return { json: async () => ({
          success: true,
          data: minimalConfig({
            translate: { enabled: false, provider: 'gemini', ollama: { url: 'http://localhost:11434', model: 'old-ollama-model' }, gemini: {}, openai: {} },
            ai_services: { tags: { enabled: true, provider: 'claude', model: 'existing-claude-model' } },
          }),
        }) };
        if (String(url).includes('/api/ollama/models')) return { json: async () => (
          succeeds ? { success: true, models: ['new-ollama-model', 'another-ollama-model'] } : { success: false }
        ) };
        return { json: async () => ({ success: true, data: {} }) };
      };
      await vm.loadConfig();
      assert.deepEqual(vm.ollamaModels, ['old-ollama-model']);
      vm.form.aiTagsProvider = 'ollama';
      const pending = aiTagsPanel().onProviderChange.call(vm);
      assert.equal(vm.form.aiTagsModel, '');
      await pending;
      if (succeeds) {
        assert.equal(vm.form.aiTagsModel, 'new-ollama-model');
        assert.ok(vm.ollamaModels.includes(vm.form.aiTagsModel));
        assert.notEqual(vm.tagsModelMemo.ollama, 'old-ollama-model');
        vm.form.aiTagsProvider = 'claude';
        vm.setTagsModel('claude', 'existing-claude-model');
        delete vm.tagsModelMemo.ollama;
        vm.form.aiTagsProvider = 'ollama';
        await aiTagsPanel().onProviderChange.call(vm);
        assert.equal(vm.form.aiTagsModel, 'new-ollama-model');
        vm.tagsModelMemo.ollama = 'remembered-ollama-model';
        await aiTagsPanel().onProviderChange.call(vm);
        assert.equal(vm.form.aiTagsModel, 'remembered-ollama-model');
      }
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('tags_preselect_only_from_server_list', async () => {
  const originalFetch = globalThis.fetch;
  try {
    for (const scenario of ['manual', 'claude', 'failure']) {
      const vm = makeFakeThis();
      let release;
      const pendingResponse = new Promise((resolve) => { release = resolve; });
      globalThis.fetch = async (url) => {
        if (String(url).includes('/api/config')) return { json: async () => ({
          success: true,
          data: minimalConfig({
            translate: {
              enabled: false, provider: 'gemini',
              ollama: { url: 'http://localhost:11434', model: 'retired-ollama-model' },
              gemini: {}, openai: {},
              claude: { model: 'old-claude-model', api_key: 'synthetic-claude-key-1234567890' },
            },
            ai_services: { tags: { enabled: true, provider: 'openai', model: 'existing-tags-model' } },
          }),
        }) };
        if (String(url).includes('/api/ollama/models')) {
          if (scenario === 'manual') return pendingResponse;
          return { json: async () => ({ success: false }) };
        }
        if (String(url).includes('/api/claude/models')) return { json: async () => ({
          success: true, models: ['claude-sonnet-new', 'claude-haiku-new'],
        }) };
        return { json: async () => ({ success: true, data: {} }) };
      };
      await vm.loadConfig();
      const manual = scenario === 'manual' ? vm.testOllamaConnection() : null;
      vm.form.aiTagsProvider = scenario === 'claude' ? 'claude' : 'ollama';
      const switching = aiTagsPanel().onProviderChange.call(vm);
      assert.equal(vm.form.aiTagsModel, '');
      if (manual) {
        await switching;
        assert.equal(vm.form.aiTagsModel, '');
        release({ json: async () => ({ success: true, models: ['fresh-ollama-model', 'next-ollama-model'] }) });
        await manual;
        assert.equal(vm.form.aiTagsModel, 'fresh-ollama-model');
        assert.notEqual(vm.tagsModelMemo.ollama, 'retired-ollama-model');
      } else {
        await switching;
        if (scenario === 'claude') {
          assert.equal(vm.form.aiTagsModel, 'claude-haiku-new');
          assert.equal(vm.tagsModelMemo.claude, 'claude-haiku-new');
        } else {
          assert.equal(vm.form.aiTagsModel, '');
          assert.notEqual(vm.tagsModelMemo.ollama, 'retired-ollama-model');
        }
      }
    }
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test('tags_save_roundtrip_keeps_siblings', async () => {
  const fakeThis = makeFakeThis();
  let putBody = null;
  const imageSimilar = {
    enabled: true,
    url: 'http://sim',
    api_key: '',
    model: 'sim-m',
    future_sim: 1,
  };
  const faces = {
    enabled: false,
    url: '',
    api_key: '',
    model: '',
    future_faces: 2,
  };
  const otherSection = { a: 1 };

  globalThis.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/ollama/models') || u.includes('/api/claude/models')) {
      return { json: async () => ({ success: true, models: [] }) };
    }
    if (u.includes('/api/config') && opts && opts.method === 'PUT') {
      putBody = JSON.parse(opts.body);
      return { json: async () => ({ success: true }) };
    }
    if (u.includes('/api/config')) {
      return {
        json: async () => ({
          success: true,
          data: minimalConfig({
            translate: {
              enabled: false,
              provider: 'gemini',
              ollama: { url: 'http://localhost:11434', model: '' },
              gemini: {},
              openai: {},
            },
            ai_services: {
              image_similar: imageSimilar,
              faces,
              other_section: otherSection,
              tags: { enabled: false, provider: '', model: '', future_tags: 7 },
            },
          }),
        }),
      };
    }
    return { json: async () => ({ success: true, data: {} }) };
  };

  await fakeThis.loadConfig.call(fakeThis);
  assert.equal(fakeThis.form.aiTagsEnabled, false);
  assert.equal(fakeThis.form.aiTagsProvider, '');
  assert.equal(fakeThis.form.aiTagsModel, '');

  fakeThis.form.aiTagsEnabled = true;
  fakeThis.form.aiTagsProvider = 'gemini';
  fakeThis.form.aiTagsModel = 'gem-x';
  await fakeThis.saveConfig.call(fakeThis);

  assert.ok(putBody, '應送出 PUT');
  assert.deepEqual(putBody.ai_services.tags, {
    enabled: true,
    provider: 'gemini',
    model: 'gem-x',
    future_tags: 7,
  });
  assert.deepEqual(putBody.ai_services.image_similar, imageSimilar);
  assert.deepEqual(putBody.ai_services.faces, faces);
  assert.deepEqual(putBody.ai_services.other_section, otherSection);
});
