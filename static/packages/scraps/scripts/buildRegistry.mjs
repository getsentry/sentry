// Regenerates registry.json from the built theme. The spec next to
// src/theme/shadcnRegistry.ts fails when the committed file is stale.
import {writeFile} from 'node:fs/promises';

import {shadcnRegistry} from '../dist/theme/shadcnRegistry.js';

await writeFile(
  new URL('../registry.json', import.meta.url),
  `${JSON.stringify(shadcnRegistry(), null, 2)}\n`
);
