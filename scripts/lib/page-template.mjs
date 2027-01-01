import { readFileSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';

const INCLUDE_RE = /^[ \t]*\{%\s+include\s+'(partials\/(?:showcase|search|settings|scanner)\/[^']+)'\s+%\}[ \t]*(\r?\n|$)/gm;
const RESIDUAL_RE = /\{%[-+]?\s*(?:include|from|import)\b[^%]*\bpartials\/(?:showcase|search|settings|scanner)\//;

export function expandPageTemplate(text, root, filename, stack = []) {
  const out = text.replace(INCLUDE_RE, (_line, target, newline) => {
    if (stack.includes(target)) throw new Error(`${filename}: include 成環 ${target}`);
    let partial;
    try { partial = readFileSync(join(root, target), 'utf8'); } catch {
      throw new Error(`${filename}: include 無法讀取 ${target}`);
    }
    const expanded = expandPageTemplate(partial, root, target, [...stack, target]);
    return newline ? expanded.replace(/\r?\n$/, '') + newline : expanded;
  });
  if (RESIDUAL_RE.test(out)) {
    throw new Error(`${filename}: 頁面子模板只能整行單引號 include`);
  }
  return out;
}

function isDefinitionAt(text, match) {
  const start = match.index + match[0].search(/\S/);
  const lineStart = text.lastIndexOf('\n', start - 1) + 1;
  const candidate = (match.index >= lineStart ? text.slice(lineStart, match.index) : '') + match[0].trimStart();
  return /^[ \t]*(?:(?:export|async|static|get|set|function|const|let|var)\s+)*(?!if\b|for\b|while\b|switch\b|catch\b)(?:[\w$]+\s*\([^)]*\)\s*\{|[\w$]+\s*:\s*(?:async\s+)?(?:function\s*\([^)]*\)|\([^)]*\)\s*=>|[\w$]+\s*=>)\s*\{|[\w$]+\s*=\s*(?:async\s+)?(?:function\s*\([^)]*\)|\([^)]*\)\s*=>|[\w$]+\s*=>)\s*\{)/.test(candidate.trimStart());
}

export function findMovedMethod(root, original, anchor) {
  if (!/^web\/static\/js\/pages\/[^/]+\/(?:state\/)?[^/]+\.js$/.test(original)) return null;
  const dir = dirname(original);
  const found = [];
  for (const name of readdirSync(join(root, dir))) {
    const file = `${dir}/${name}`;
    if (!name.endsWith('.js') || file === original) continue;
    const text = readFileSync(join(root, file), 'utf8');
    const regex = new RegExp(anchor.source, anchor.flags.includes('g') ? anchor.flags : `${anchor.flags}g`);
    const matches = [...text.matchAll(regex)].filter(match => {
      return isDefinitionAt(text, match);
    });
    if (matches.length) found.push({ file, text: text.slice(matches[0].index) });
  }
  if (found.length !== 1) return null;
  return found[0];
}
