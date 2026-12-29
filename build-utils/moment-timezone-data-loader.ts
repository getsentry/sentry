import {createRequire} from 'node:module';

import type {LoaderDefinitionFunction} from '@rspack/core';

type MomentTimezoneDataLoaderOptions = {endYear: number; startYear: number};

type PackedData = {
  countries: string[];
  links: string[];
  version: string;
  zones: string[];
};

type MomentTimezoneUtils = {
  tz: {
    filterLinkPack: (
      data: {links: string[]; version: string; zones: unknown[]},
      startYear: number,
      endYear: number
    ) => PackedData;
    unpack: (zone: string) => unknown;
  };
};

/**
 * Trims moment-timezone's packed data to a range of years. Dates outside the
 * range still format, but without the right daylight saving offset.
 */
const momentTimezoneDataLoader: LoaderDefinitionFunction<MomentTimezoneDataLoaderOptions> =
  function (source) {
    const {startYear, endYear} = this.getOptions();
    const {version, zones, links}: PackedData = JSON.parse(source);

    // Load the utils from the same copy of the package as the data
    const {tz}: MomentTimezoneUtils = createRequire(this.resourcePath)(
      '../../moment-timezone-utils.js'
    );
    const trimmed = tz.filterLinkPack(
      {version, zones: zones.map(zone => tz.unpack(zone)), links},
      startYear,
      endYear
    );

    // Zones that become identical once trimmed are merged into links, which can
    // leave existing links pointing at another link. Moment only follows one
    // level, so point every link directly at a zone.
    const targets = new Map(
      trimmed.links.map(link => {
        const [target, alias] = link.split('|');
        return [alias!, target!];
      })
    );
    const resolveZone = (name: string): string => {
      const target = targets.get(name);
      return target ? resolveZone(target) : name;
    };

    return JSON.stringify({
      version,
      zones: trimmed.zones,
      links: Array.from(targets.keys(), alias => `${resolveZone(alias)}|${alias}`),
      // Only used by moment.tz.countries() and zonesForCountry(), which we don't call
      countries: [],
    });
  };

export default momentTimezoneDataLoader;
