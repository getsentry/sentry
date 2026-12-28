import {createParser, parseAsInteger} from 'nuqs';

import type {QueryValue} from 'sentry/utils/queryString';
import {loadQueryParams} from 'sentry/utils/url/queryParamsFromLocation';

export const ZOOM_START = 'startDuration';
export const ZOOM_END = 'endDuration';

const histogramZoomParsers = {
  // A present but unparseable start still zooms from 0.
  [ZOOM_START]: createParser({
    parse: value => parseAsInteger.parse(value) ?? 0,
    serialize: String,
  }),
  [ZOOM_END]: parseAsInteger,
};

export function decodeHistogramZoom(
  query: Partial<Record<typeof ZOOM_START | typeof ZOOM_END, QueryValue>>
) {
  const zoom = loadQueryParams(histogramZoomParsers, query);

  return {min: zoom[ZOOM_START] ?? undefined, max: zoom[ZOOM_END] ?? undefined};
}
