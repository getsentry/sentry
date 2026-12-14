import {useLocation} from 'react-router';
import isEqual from 'lodash/isEqual';

import * as qs from 'sentry/utils/url/qs';

import {createIssueViewFromUrl} from './createIssueViewFromUrl';
import {getIssueViewQueryParams} from './getIssueViewQueryParams';
import {useSelectedGroupSearchView} from './useSelectedGroupSeachView';

export function useIssueViewUnsavedChanges() {
  const {data: view} = useSelectedGroupSearchView();
  const {search} = useLocation();

  if (!view) {
    return {hasUnsavedChanges: false};
  }

  const currentViewData = createIssueViewFromUrl(
    qs.stringify(getIssueViewQueryParams({view}))
  );
  const viewFromUrl = createIssueViewFromUrl(search, view.querySort);

  const hasUnsavedChanges = !isEqual(currentViewData, viewFromUrl);

  return {
    hasUnsavedChanges,
    changedParams: {
      query: !isEqual(currentViewData.query, viewFromUrl.query),
      querySort: !isEqual(currentViewData.querySort, viewFromUrl.querySort),
      projects: !isEqual(currentViewData.projects, viewFromUrl.projects),
      environments: !isEqual(currentViewData.environments, viewFromUrl.environments),
      timeFilters: !isEqual(currentViewData.timeFilters, viewFromUrl.timeFilters),
    },
  };
}
