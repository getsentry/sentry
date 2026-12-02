// Regenerates registry.json from the package build. The spec next to
// src/shadcn/index.ts fails when the committed file is stale.
import {writeFile} from 'node:fs/promises';

import {generateShadcnRegistry} from '../dist/shadcn/index.js';

await writeFile(
  new URL('../registry.json', import.meta.url),
  `${JSON.stringify(generateShadcnRegistry(), null, 2)}\n`
);
