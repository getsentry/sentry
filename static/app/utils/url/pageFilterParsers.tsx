import {createLoader, parseAsString} from 'nuqs';

import {parseAsStringArray} from './parseAsStringArray';

export const pageFilterParsers = {
  end: parseAsString.withDefault(''),
  environment: parseAsStringArray,
  project: parseAsStringArray,
  start: parseAsString.withDefault(''),
  statsPeriod: parseAsString.withDefault(''),
  utc: parseAsString.withDefault(''),
};

export const loadProjectQuery = createLoader({project: pageFilterParsers.project});
