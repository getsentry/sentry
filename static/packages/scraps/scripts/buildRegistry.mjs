// Regenerates registry.json and the files its items install from the package
// build. The spec next to src/shadcn/index.ts fails when either is stale.
import {execFileSync} from 'node:child_process';
import {writeFile} from 'node:fs/promises';

import {generateShadcnRegistry, shadcnUiFiles} from '../dist/shadcn/index.js';

const packageDir = new URL('../', import.meta.url);
const registry = new URL('registry.json', packageDir);

await writeFile(registry, JSON.stringify(generateShadcnRegistry()));
await Promise.all(
  shadcnUiFiles().map(({path, content}) => writeFile(new URL(path, packageDir), content))
);

execFileSync('pnpm', ['exec', 'oxfmt', registry.pathname], {stdio: 'inherit'});
