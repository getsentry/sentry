import {useEffect} from 'react';
import {useQueryState} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {featureFlagDrawerPlatforms} from 'sentry/data/platformCategories';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';

import {useGroupDistributionsDrawer} from './groupDistributions/useGroupDistributionsDrawer';
import {useIssueActivityDrawer} from './hooks/useIssueActivityDrawer';
import {useMergedIssuesDrawer} from './hooks/useMergedIssuesDrawer';
import {useSimilarIssuesDrawer} from './hooks/useSimilarIssuesDrawer';
import {issueDrawerQueryParsers} from './issueDrawer';
import {IssueDrawer} from './types';

interface UseIssueDrawersFromUrlOptions {
  group: Group;
  project: Project;
  enabled?: boolean;
}

/** Key the calling component by issue ID so switching issues closes the previous drawer. */
export function useIssueDrawersFromUrl({
  group,
  project,
  enabled = true,
}: UseIssueDrawersFromUrlOptions): {drawer: IssueDrawer | null} {
  const {openDistributionsDrawer} = useGroupDistributionsDrawer({
    group,
    includeFeatureFlagsTab: featureFlagDrawerPlatforms.includes(
      project.platform ?? 'other'
    ),
  });
  const {openSimilarIssuesDrawer} = useSimilarIssuesDrawer({group, project});
  const {openMergedIssuesDrawer} = useMergedIssuesDrawer({group, project});
  const {openIssueActivityDrawer} = useIssueActivityDrawer({group});
  const {isAnyDrawerOpen, closeDrawer} = useDrawer();

  // nuqs flips this as soon as the drawer closes, before the URL catches up,
  // so closing the drawer doesn't reopen it.
  const [drawer] = useQueryState('drawer', issueDrawerQueryParsers.drawer);

  useEffect(() => closeDrawer, [closeDrawer]);

  useEffect(() => {
    if (!enabled || isAnyDrawerOpen) {
      return;
    }

    if (drawer === IssueDrawer.DISTRIBUTIONS) {
      // Tag and feature flag distributions.
      openDistributionsDrawer();
    } else if (drawer === IssueDrawer.SIMILAR_ISSUES) {
      openSimilarIssuesDrawer();
    } else if (drawer === IssueDrawer.MERGED) {
      openMergedIssuesDrawer();
    } else if (drawer === IssueDrawer.ACTIVITY) {
      openIssueActivityDrawer();
    }
  }, [
    drawer,
    enabled,
    isAnyDrawerOpen,
    openDistributionsDrawer,
    openSimilarIssuesDrawer,
    openMergedIssuesDrawer,
    openIssueActivityDrawer,
  ]);

  return {drawer};
}
