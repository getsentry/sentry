import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {SpanFields} from 'sentry/views/insights/types';

import {BrowserType} from './queryParameterDecoders/browserType';

export type DeviceType = 'desktop' | 'mobile';

// Relay scores these browsers on the mobile curve, and every other browser,
// including ones it doesn't know, on the desktop curve. See
// `_get_mobile_browser_performance_profiles` in `src/sentry/relay/config/__init__.py`.
export const MOBILE_BROWSER_TYPES: BrowserType[] = [
  BrowserType.CHROME_MOBILE,
  BrowserType.FIREFOX_MOBILE,
  BrowserType.SAFARI_MOBILE,
  BrowserType.EDGE_MOBILE,
  BrowserType.OPERA_MOBILE,
];

function getDeviceType(browserType: BrowserType): DeviceType {
  return MOBILE_BROWSER_TYPES.includes(browserType) ? 'mobile' : 'desktop';
}

/**
 * Returns the device type that every selected browser has, or `undefined`
 * when no browser is selected or the selection has both device types.
 */
export function getSharedDeviceType(browserTypes: BrowserType[]): DeviceType | undefined {
  const deviceTypes = new Set(
    browserTypes.filter(browserType => browserType !== BrowserType.ALL).map(getDeviceType)
  );
  return deviceTypes.size === 1 ? [...deviceTypes][0] : undefined;
}

type BrowserFilter = {key: string; values: string[]};

/**
 * Returns the `browser.name` filter for the selected browsers, narrowed to
 * `deviceType` when one is given, or `undefined` when nothing needs filtering.
 * With no browsers selected, `deviceType` alone picks every browser Relay
 * scores on that device type's curve. `deviceType` must match at least one
 * selected browser, which `useDeviceType` guarantees.
 */
export function getBrowserFilter(
  browserTypes: BrowserType[] = [],
  deviceType?: DeviceType
): BrowserFilter | undefined {
  const selected = browserTypes.filter(
    browserType =>
      browserType !== BrowserType.ALL &&
      (!deviceType || getDeviceType(browserType) === deviceType)
  );

  if (selected.length) {
    return {key: SpanFields.BROWSER_NAME, values: selected};
  }
  if (deviceType === 'mobile') {
    return {key: SpanFields.BROWSER_NAME, values: [...MOBILE_BROWSER_TYPES]};
  }
  if (deviceType === 'desktop') {
    return {key: `!${SpanFields.BROWSER_NAME}`, values: [...MOBILE_BROWSER_TYPES]};
  }
  return undefined;
}

/**
 * Search for the trace metrics variant of the panels: the dashboard's filters
 * plus the device type.
 */
export function getMetricsSearch(
  metricsQuery = '',
  browserTypes?: BrowserType[],
  deviceType?: DeviceType
) {
  const search = new MutableSearch('');
  const browserFilter = getBrowserFilter(browserTypes, deviceType);
  if (browserFilter) {
    search.addFilterValueList(browserFilter.key, browserFilter.values);
  }
  return `${metricsQuery} ${search.formatString()}`.trim();
}
