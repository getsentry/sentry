import {ThemeFixture} from 'sentry-fixture/theme';

import {renderHookWithProviders} from 'sentry-test/reactTestingLibrary';

import {
  BreadcrumbLevelType,
  BreadcrumbType,
  type RawCrumb,
} from 'sentry/types/breadcrumbs';

import {getEnhancedBreadcrumbsFromValues, useBreadcrumbFilters} from './utils';

const timestamp = '2019-05-21T18:00:48.76Z';

function makeCrumb(type: BreadcrumbType, category: string): RawCrumb {
  return {type, category, level: BreadcrumbLevelType.INFO, timestamp} as RawCrumb;
}

describe('useBreadcrumbFilters', () => {
  it('lists one type option for crumb types that share a filter', () => {
    const crumbs = getEnhancedBreadcrumbsFromValues({
      theme: ThemeFixture(),
      breadcrumbs: [
        makeCrumb(BreadcrumbType.USER, 'user'),
        makeCrumb(BreadcrumbType.UI, 'ui.click'),
        makeCrumb(BreadcrumbType.NAVIGATION, 'navigation'),
      ],
    });

    const {result} = renderHookWithProviders(() => useBreadcrumbFilters(crumbs));

    const typeSection = result.current.filterOptions.find(
      section => section.key === 'types'
    );
    expect(typeSection?.options.map(option => option.value)).toEqual([
      'type-Navigation',
      'type-User Action',
    ]);

    const userActionCrumbs = result.current.applyFilters(crumbs, ['type-User Action']);
    expect(userActionCrumbs.map(ec => ec.breadcrumb.type)).toEqual([
      BreadcrumbType.USER,
      BreadcrumbType.UI,
    ]);
  });
});
