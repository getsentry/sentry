import type {Location} from 'history';
import {createLoader, type inferParserType, type ParserMap} from 'nuqs';

import * as qs from './qs';

export type QueryParamsValues<Parsers extends ParserMap> = inferParserType<Parsers>;

/**
 * Changes to apply to a page's query params.
 *  - `undefined` leaves a key as is
 *  - `null` removes it the key
 *  - any other value overrides the key
 */
export type QueryParamsUpdates<Parsers extends ParserMap> = {
  [Key in keyof Parsers]?: inferParserType<Parsers>[Key] | null;
};

export function loadQueryParamsFromLocation<Parsers extends ParserMap>(
  parsers: Parsers,
  location: Location
) {
  return createLoader(parsers)(qs.stringify(location.query));
}

export function applyQueryParamsUpdates<Parsers extends ParserMap>(
  parsers: Parsers,
  location: Location,
  updates: QueryParamsUpdates<Parsers>
): Location {
  const target: Location = {...location, query: {...location.query}};

  for (const key of Object.keys(updates) as Array<keyof Parsers & string>) {
    const value = updates[key];
    if (value === undefined) {
      continue;
    }
    if (value === null) {
      if (target.query[key]) {
        delete target.query[key];
      }
      continue;
    }
    const serialize = parsers[key]?.serialize;
    target.query[key] = serialize ? serialize(value) : value;
  }

  return target;
}
