import {existsSync, readdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join, resolve} from 'node:path';

import {smoothBalance} from './smoothBalance.ts';

// actions/download-artifact places each artifact in its own subdirectory:
//
//   artifacts/
//     jest-balance-0/
//       static%2Fapp.json
//       static%2FgsApp.json
//     jest-balance-1/
//       static%2Fapp.json
//       static%2FgsApp.json
//     ...
//
// This script merges them into a single jest-balance.json at the repo root,
// blended with the previous jest-balance.json when that file exists.

const [artifactsDir, previousBalancePath] = process.argv.slice(2);
if (!artifactsDir || !previousBalancePath) {
  console.error('Usage: node combine.ts <artifacts-dir> <previous-jest-balance.json>');
  process.exit(1);
}

const combined: Record<string, number> = {};

for (const folder of readdirSync(artifactsDir)) {
  const dir = join(artifactsDir, folder);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.json'))) {
    const data: Record<string, number> = JSON.parse(
      readFileSync(join(dir, file), 'utf8')
    );
    Object.assign(combined, data);
  }
}

// The download step is skipped on manual runs, which replace the balance, and
// when master has no unexpired jest-balance.json. With no previous file, there is
// nothing to blend with, and files without a new duration are left out.
let previous: Record<string, number> = {};
if (existsSync(previousBalancePath)) {
  previous = JSON.parse(readFileSync(previousBalancePath, 'utf8'));
} else {
  console.warn(`No previous balance at ${previousBalancePath}, using new durations`);
}

// A file that failed, or whose shard crashed, has no new duration. Keep its
// previous one as long as the file still exists.
for (const [test, duration] of Object.entries(previous)) {
  if (!(test in combined) && existsSync(join('.', test))) {
    combined[test] = duration;
  }
}

const sorted = Object.fromEntries(
  Object.entries(smoothBalance(combined, previous)).sort(([a], [b]) => a.localeCompare(b))
);

const outputPath = resolve('jest-balance.json');
writeFileSync(outputPath, JSON.stringify(sorted, null, '\t'));
console.log(`Combined ${Object.keys(sorted).length} test entries into ${outputPath}`);
