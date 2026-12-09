import {lazy, useCallback} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {MERGED_CURSOR_QUERY_KEY} from 'sentry/views/issueDetails/groupMerged/useGroupMerged';
import {
  issueDrawerQueryParsers,
  shouldCloseIssueDrawer,
} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

const LazyMergedIssuesDrawer = lazy(() =>
  import('sentry/views/issueDetails/groupMerged/mergedIssuesDrawer').then(m => ({
    default: m.MergedIssuesDrawer,
  }))
);

// Cleared with the drawer when it closes.
const mergedIssuesDrawerQueryParsers = {
  ...issueDrawerQueryParsers,
  [MERGED_CURSOR_QUERY_KEY]: parseAsString,
};

export function useMergedIssuesDrawer({
  group,
  project,
}: {
  group: Group;
  project: Project;
}) {
  const {openDrawer} = useDrawer();
  const organization = useOrganization();
  const [, setDrawerQuery] = useQueryStates(mergedIssuesDrawerQueryParsers);

  const openMergedIssuesDrawer = useCallback(() => {
    trackAnalytics('issue_details.merged_issues.drawer_opened', {
      organization,
      group_id: group.id,
      project_id: project.id,
    });
    openDrawer(
      () => (
        <LazyLoad
          LazyComponent={LazyMergedIssuesDrawer}
          group={group}
          project={project}
        />
      ),
      {
        ariaLabel: t('Merged Issues'),
        drawerKey: 'merged-issues-drawer',
        shouldCloseOnInteractOutside: () => false,
        onClose: () => {
          void setDrawerQuery(null, {history: 'replace'});
        },
        shouldCloseOnLocationChange: nextLocation =>
          shouldCloseIssueDrawer({drawer: IssueDrawer.MERGED, nextLocation}),
      }
    );
  }, [openDrawer, group, project, setDrawerQuery, organization]);

  return {openMergedIssuesDrawer};
}
