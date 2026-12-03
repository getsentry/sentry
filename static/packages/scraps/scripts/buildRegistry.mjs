// Regenerates registry.json and the files its items install from the package
// build. The spec next to src/shadcn/index.ts fails when either is stale.
import {execFileSync} from 'node:child_process';
import {writeFile} from 'node:fs/promises';

import {generateShadcnRegistry, shadcnUiFiles} from '../dist/shadcn/index.js';

const files = [
  {path: 'registry.json', content: JSON.stringify(generateShadcnRegistry())},
  ...shadcnUiFiles(),
].map(({path, content}) => ({
  path: new URL(path, new URL('../', import.meta.url)).pathname,
  content,
}));

await Promise.all(files.map(({path, content}) => writeFile(path, content)));
execFileSync('pnpm', ['exec', 'oxfmt', ...files.map(({path}) => path)], {
  stdio: 'inherit',
});
