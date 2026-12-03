// Regenerates registry.json and the files its items install from the package
// build. The spec next to src/shadcn/index.ts fails when either is stale.
import {execFileSync} from 'node:child_process';
import {writeFile} from 'node:fs/promises';

import {generateShadcnRegistry, shadcnUiFiles} from '../dist/shadcn/index.js';

const packageDir = new URL('../', import.meta.url);
const registry = new URL('registry.json', packageDir);

await writeFile(registry, JSON.stringify(generateShadcnRegistry()));
const uiFiles = shadcnUiFiles().map(({path, content}) => ({
  url: new URL(path, packageDir),
  content,
}));
await Promise.all(uiFiles.map(({url, content}) => writeFile(url, content)));

execFileSync(
  'pnpm',
  ['exec', 'oxfmt', registry.pathname, ...uiFiles.map(({url}) => url.pathname)],
  {stdio: 'inherit'}
);
