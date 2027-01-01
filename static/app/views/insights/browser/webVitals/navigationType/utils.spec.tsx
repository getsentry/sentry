import {WidgetType} from 'sentry/views/dashboards/types';
import {WEB_VITALS_NAVIGATION_TYPE_FILTER} from 'sentry/views/dashboards/utils/prebuiltConfigs/webVitals/webVitals';

import {
  buildNavigationTypeGlobalFilter,
  getNavigationTypeDataset,
  NAVIGATION_TYPE_BUCKET_ORDER,
  NavigationTypeBucket,
} from './settings';
import {hidesNavigationTypeChip, showsNavigationTypeSwitcher} from './utils';

describe('hidesNavigationTypeChip', () => {
  // A chip that actually filters, e.g. one picked by hand on a duplicate.
  const {isTemporary: _, ...activeChip} = buildNavigationTypeGlobalFilter([
    NavigationTypeBucket.BFCACHE,
  ]);

  it('hides the chip where the switcher replaces it', () => {
    expect(hidesNavigationTypeChip(WEB_VITALS_NAVIGATION_TYPE_FILTER, true)).toBe(true);
    expect(
      hidesNavigationTypeChip(
        buildNavigationTypeGlobalFilter(
          NAVIGATION_TYPE_BUCKET_ORDER,
          WidgetType.TRACEMETRICS
        ),
        true
      )
    ).toBe(true);
  });

  it('shows the chip where the switcher is not shown', () => {
    expect(hidesNavigationTypeChip(WEB_VITALS_NAVIGATION_TYPE_FILTER, false)).toBe(false);
  });

  it('never hides a chip that is actually filtering', () => {
    expect(hidesNavigationTypeChip(activeChip, false)).toBe(false);
  });

  it('leaves other filters alone', () => {
    expect(
      hidesNavigationTypeChip(
        {
          ...WEB_VITALS_NAVIGATION_TYPE_FILTER,
          tag: {key: 'browser.name', name: 'browser.name'},
        },
        true
      )
    ).toBe(false);
  });
});

describe('showsNavigationTypeSwitcher', () => {
  it('always shows on the web vitals dashboards', () => {
    expect(showsNavigationTypeSwitcher([], true)).toBe(true);
  });

  it('shows on a copy that carries the filter', () => {
    expect(showsNavigationTypeSwitcher([WEB_VITALS_NAVIGATION_TYPE_FILTER], false)).toBe(
      true
    );
  });

  it('shows on a metrics backed copy that carries the filter', () => {
    expect(
      showsNavigationTypeSwitcher(
        [
          buildNavigationTypeGlobalFilter(
            NAVIGATION_TYPE_BUCKET_ORDER,
            WidgetType.TRACEMETRICS
          ),
        ],
        false
      )
    ).toBe(true);
  });

  it('stays off on a dashboard without the filter', () => {
    expect(showsNavigationTypeSwitcher([], false)).toBe(false);
  });

  it('stays off for a hand-picked value it cannot represent', () => {
    expect(
      showsNavigationTypeSwitcher(
        [
          {
            ...WEB_VITALS_NAVIGATION_TYPE_FILTER,
            value: 'browser.navigation.type:[navigate]',
          },
        ],
        false
      )
    ).toBe(false);
  });
});

describe('getNavigationTypeDataset', () => {
  it('falls back to spans for a dashboard without the filter', () => {
    expect(getNavigationTypeDataset([])).toBe(WidgetType.SPANS);
  });

  it('reads the dataset from the filter the dashboard carries', () => {
    expect(
      getNavigationTypeDataset([
        buildNavigationTypeGlobalFilter(
          NAVIGATION_TYPE_BUCKET_ORDER,
          WidgetType.TRACEMETRICS
        ),
      ])
    ).toBe(WidgetType.TRACEMETRICS);
  });
});
