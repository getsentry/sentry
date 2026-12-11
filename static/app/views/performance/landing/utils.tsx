import type {Location} from 'react-router';

import {t} from 'sentry/locale';
import type {TableDataRow} from 'sentry/utils/discover/discoverQuery';
import type {EventView} from 'sentry/utils/discover/eventView';
import {decodeScalar, type QueryValue} from 'sentry/utils/queryString';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import * as qs from 'sentry/utils/url/qs';

export enum LandingDisplayField {
  ALL = 'all',
  FRONTEND_PAGELOAD = 'frontend_pageload',
  FRONTEND_OTHER = 'frontend_other',
  BACKEND = 'backend',
  MOBILE = 'mobile',
}

// TODO Abdullah Khan: Remove code for Web Vitals tab in performance landing
// page when new starfish web vitals module is mature.
const LANDING_DISPLAYS = [
  {label: t('All Transactions'), field: LandingDisplayField.ALL},
  {label: t('Frontend'), field: LandingDisplayField.FRONTEND_OTHER},
  {label: t('Backend'), field: LandingDisplayField.BACKEND},
  {label: t('Mobile'), field: LandingDisplayField.MOBILE},
];

export function excludeTransaction(
  transaction: TableDataRow[string],
  props: {
    eventView: EventView;
    location: Pick<Location, 'pathname' | 'search'>;
    navigate: (to: {pathname: string; search: string}) => void;
  }
) {
  const {eventView, location, navigate} = props;

  const searchConditions = new MutableSearch(eventView.query);
  searchConditions.addFilterValues('!transaction', [`${transaction}`]);

  navigate({
    pathname: location.pathname,
    search: qs.stringifySearch({
      ...qs.parse(location.search),
      cursor: undefined,
      query: searchConditions.formatString(),
    }),
  });
}

export function getLandingDisplayFromParam(landingDisplay: QueryValue) {
  const landingField = decodeScalar(landingDisplay);

  const display = LANDING_DISPLAYS.find(({field}) => field === landingField);
  return display;
}

export function checkIsReactNative(eventView: EventView) {
  // only react native should contain the stall percentage column
  return eventView
    .getFields()
    .some(field => field.includes('measurements.stall_percentage'));
}
