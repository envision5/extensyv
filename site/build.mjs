// Static assembler for the Extensyv marketing site.
// Zero dependencies. One source of truth for <head>, nav and footer.
//
//   node build.mjs            build src/ -> dist/
//   node build.mjs --check    build, then verify every referenced asset exists
//
// A page is src/pages/<name>.html. Its first lines may carry front matter as
// HTML comments, so the file stays a valid standalone document:
//
//   <!--@title: ...-->
//   <!--@description: ...-->
//   <!--@nav: how-->
//   <!--@announce: false-->
//
// Everything after the front matter is injected into layout.html at {{body}}.

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, 'src');
const DIST = path.join(here, 'dist');
const check = process.argv.includes('--check');

const problems = [];
const fail = (msg) => problems.push(msg);

function read(file) {
  const p = path.join(SRC, file);
  if (!fs.existsSync(p)) {
    fail(`missing file: src/${file}`);
    return '';
  }
  return fs.readFileSync(p, 'utf8');
}

function parseFrontMatter(raw, name) {
  const meta = {
    title: 'Extensyv',
    description: '',
    nav: '',
    announce: 'true',
    ogImage: 'assets/img/card.png',
  };
  let body = raw;
  const re = /^\s*<!--@([a-zA-Z]+):\s*([\s\S]*?)-->\s*$/gm;
  let m;
  while ((m = re.exec(raw)) !== null) {
    const key = m[1];
    const value = m[2].trim();
    if (!(key in meta)) {
      fail(`${name}: unknown front-matter key "@${key}"`);
      continue;
    }
    meta[key] = value;
    body = body.replace(m[0], '');
  }
  return { meta, body: body.trim() };
}

// ------------------------------------------------------------------ assets

function copyDir(from, to) {
  if (!fs.existsSync(from)) {
    fail(`missing directory: src/${path.relative(SRC, from)}`);
    return;
  }
  fs.mkdirSync(to, { recursive: true });
  for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
    const s = path.join(from, entry.name);
    const d = path.join(to, entry.name);
    if (entry.isDirectory()) copyDir(s, d);
    else fs.copyFileSync(s, d);
  }
}

// ------------------------------------------------------------------- build

fs.rmSync(DIST, { recursive: true, force: true });
fs.mkdirSync(DIST, { recursive: true });

const layout = read('layout.html');
const nav = read('partials/nav.html');
const footer = read('partials/footer.html');

const pageDir = path.join(SRC, 'pages');
const pages = fs.existsSync(pageDir)
  ? fs.readdirSync(pageDir).filter((f) => f.endsWith('.html')).sort()
  : [];

// An empty scan must be loud: a silently skipped build is worse than a failed one.
if (pages.length === 0) fail('no pages found in src/pages — nothing was built');

const built = [];
for (const file of pages) {
  const name = file.replace(/\.html$/, '');
  const raw = fs.readFileSync(path.join(pageDir, file), 'utf8');
  const { meta, body } = parseFrontMatter(raw, file);

  if (!meta.description) fail(`${file}: no @description`);
  if (!meta.title || meta.title === 'Extensyv') fail(`${file}: no @title`);

  const navHtml = nav.replace(/\{\{nav:([a-z-]+)\}\}/g, (_, key) =>
    key === meta.nav ? ' aria-current="page"' : ''
  );

  let html = layout
    .replaceAll('{{title}}', meta.title)
    .replaceAll('{{description}}', meta.description)
    .replaceAll('{{canonical}}', `https://extensyv.com/${name === 'index' ? '' : name}`)
    .replaceAll('{{ogImage}}', meta.ogImage)
    .replaceAll('{{announce}}', meta.announce === 'false' ? '' : read('partials/announce.html').trim())
    .replace('{{nav}}', navHtml.trim())
    .replace('{{body}}', body)
    .replace('{{footer}}', footer.trim());

  if (html.includes('{{')) {
    const leftovers = [...html.matchAll(/\{\{[^}]*\}\}/g)].map((x) => x[0]);
    fail(`${file}: unresolved placeholders ${[...new Set(leftovers)].join(', ')}`);
  }

  fs.writeFileSync(path.join(DIST, file), html);
  built.push(file);
}

for (const dir of ['assets', 'styles', 'scripts']) copyDir(path.join(SRC, dir), path.join(DIST, dir));

// ------------------------------------------------------------------- check

if (check) {
  const assetRe = /(?:src|href)="((?!https?:|mailto:|tel:|data:|#|\{\{)[^"]+)"/g;
  for (const file of built) {
    const html = fs.readFileSync(path.join(DIST, file), 'utf8');
    for (const m of html.matchAll(assetRe)) {
      const ref = m[1].split('?')[0].split('#')[0];
      if (!ref) continue;
      const target = path.join(DIST, ref);
      if (!fs.existsSync(target)) fail(`${file}: broken reference "${m[1]}"`);
    }
  }
  // Every page must link to every other page, or the nav has drifted.
  const index = fs.readFileSync(path.join(DIST, 'index.html'), 'utf8');
  for (const file of built) {
    if (file === 'index.html') continue;
    if (!index.includes(`href="${file}"`)) fail(`index.html: no link to ${file}`);
  }
}

// ------------------------------------------------------------------ report

if (problems.length) {
  console.error(`\nBuild finished with ${problems.length} problem(s):`);
  for (const p of problems) console.error(`  ✗ ${p}`);
  process.exit(1);
}

console.log(`Built ${built.length} page(s) -> dist/`);
for (const f of built) console.log(`  · ${f}`);
if (check) console.log('All referenced assets and cross-page links resolve.');
