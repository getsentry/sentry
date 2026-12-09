// Generates static/app/utils/momentTimezoneData.json, the year-filtered zone
// data loaded by static/app/utils/momentTimezoneSlim.cjs.
//
// Usage: node scripts/generateMomentTimezoneData.ts [startYear] [endYear]
import fs from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';

interface PackedBundle {
  links: string[];
  version: string;
  zones: string[];
  countries?: string[];
}

interface TimezoneUtils {
  tz: {
    filterLinkPack: (
      input: {links: string[]; version: string; zones: unknown[]},
      start: number,
      end: number
    ) => PackedBundle;
    unpack: (zone: string) => unknown;
  };
}

// moment-timezone is a dependency of the static/app workspace package.
const appRequire = createRequire(
  path.join(import.meta.dirname, '../static/app/package.json')
);
const tzUtils: TimezoneUtils = appRequire('moment-timezone/moment-timezone-utils');
const latest: PackedBundle = appRequire('moment-timezone/data/packed/latest.json');

const startYear = Number(process.argv[2] ?? 2008);
const endYear = Number(process.argv[3] ?? 2040);
const outFile = path.join(
  import.meta.dirname,
  '../static/app/utils/momentTimezoneData.json'
);

const out = tzUtils.tz.filterLinkPack(
  {
    version: latest.version,
    zones: latest.zones.map(zone => tzUtils.tz.unpack(zone)),
    links: latest.links,
  },
  startYear,
  endYear
);

// filterLinkPack keeps the original links even when their target zone was
// folded into another zone. Point every link at a zone that still exists.
const zoneNames = new Set(out.zones.map(zone => zone.split('|')[0]!));
const targets = new Map<string, string>();
for (const link of out.links) {
  const [target, alias] = link.split('|');
  targets.set(alias!, target!);
}

function resolveZone(name: string): string {
  let resolved = name;
  while (!zoneNames.has(resolved) && targets.has(resolved)) {
    resolved = targets.get(resolved)!;
  }
  return resolved;
}

out.links = [
  ...new Set(
    out.links.map(link => {
      const [target, alias] = link.split('|');
      return `${resolveZone(target!)}|${alias}`;
    })
  ),
].sort();
out.countries = [];

fs.writeFileSync(outFile, JSON.stringify(out));
