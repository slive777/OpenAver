import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, dirname } from 'node:path';
import { expandPageTemplate, findMovedMethod } from '../lib/page-template.mjs';

function scratch(fn) {
  const root = mkdtempSync(join(tmpdir(), 'page-template-'));
  try { fn(root); } finally { rmSync(root, { recursive: true, force: true }); }
}
function put(root, path, text) {
  const file = join(root, path);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, text);
}

test('expand_inlines_whole_line_include', () => scratch(root => {
  for (const ending of ['', '\n']) {
    put(root, 'partials/showcase/a.html', `one\ntwo${ending}`);
    assert.equal(expandPageTemplate("before\n{% include 'partials/showcase/a.html' %}\nafter", root, 'showcase.html'), 'before\none\ntwo\nafter');
  }
}));

test('expand_rejects_unsupported_include', () => scratch(root => {
  for (const tag of ["x {% include 'partials/showcase/a.html' %}", '{% include "partials/showcase/a.html" %}', "{%- include 'partials/showcase/a.html' %}", "{%+ include 'partials/showcase/a.html' %}", "{% from 'partials/showcase/a.html' import x %}", "{% import 'partials/showcase/a.html' as x %}"]) {
    assert.throws(() => expandPageTemplate(tag, root, 'showcase.html'), /頁面子模板只能整行單引號 include/);
  }
  assert.equal(expandPageTemplate("{% include 'partials/ai_connections.html' %}", root, 'showcase.html'), "{% include 'partials/ai_connections.html' %}");
  assert.throws(() => expandPageTemplate("{% include 'partials/showcase/missing.html' %}", root, 'showcase.html'), /missing.html/);
  put(root, 'partials/showcase/loop.html', "{% include 'partials/showcase/loop.html' %}");
  assert.throws(() => expandPageTemplate("{% include 'partials/showcase/loop.html' %}", root, 'showcase.html'), /成環.*loop.html/);
}));

test('moved_method_only_unique_definition', () => scratch(root => {
  const original = 'web/static/js/pages/showcase/a.js';
  const anchor = /foo\(\)\s*\{/;
  put(root, 'web/static/js/pages/showcase/b.js', 'this.foo() {\n}\nif (foo()) {\n}\n');
  assert.equal(findMovedMethod(root, original, anchor), null);
  put(root, 'web/static/js/pages/showcase/b.js', '// foo() {\nfoo() { return 1; }\n');
  const found = findMovedMethod(root, original, anchor);
  assert.ok(found);
  assert.ok(found.text.startsWith('foo() { return 1; }'));
  assert.ok(findMovedMethod(root, original, /(?:^|\n)\s*foo\(\)\s*\{/));
  put(root, 'web/static/js/pages/showcase/c.js', 'foo() { return 2; }\n');
  assert.equal(findMovedMethod(root, original, anchor), null);
}));
