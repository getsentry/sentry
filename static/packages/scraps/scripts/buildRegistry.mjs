// Regenerates registry.json from the package build and the files in
// src/shadcn/ui. The spec next to src/shadcn/index.ts fails when it is stale.
import {execFileSync} from 'node:child_process';
import {readdir, readFile, writeFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';

import {generateShadcnRegistry} from '../dist/shadcn/index.js';

const uiDir = new URL('../src/shadcn/ui/', import.meta.url);
const uiFiles = await Promise.all(
  (await readdir(uiDir))
    .sort()
    .map(async name => ({name, source: await readFile(new URL(name, uiDir), 'utf8')}))
);
const registry = new URL('../registry.json', import.meta.url);

await writeFile(registry, JSON.stringify(generateShadcnRegistry(uiFiles)));
execFileSync('pnpm', ['exec', 'oxfmt', fileURLToPath(registry)], {stdio: 'inherit'});
