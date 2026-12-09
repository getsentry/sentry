import {lazy, useCallback} from 'react';
import {useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  issueDrawerQueryParsers,
  shouldCloseIssueDrawer,
} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

const LazySimilarIssuesDrawer = lazy(() =>
  import('sentry/views/issueDetails/groupSimilarIssues/similarIssuesDrawer').then(m => ({
    default: m.SimilarIssuesDrawer,
  }))
);

export function useSimilarIssuesDrawer({
  group,
  project,
}: {
  group: Group;
  project: Project;
}) {
  const {openDrawer} = useDrawer();
  const organization = useOrganization();
  const [, setDrawerQuery] = useQueryStates(issueDrawerQueryParsers);

  const openSimilarIssuesDrawer = useCallback(() => {
    trackAnalytics('issue_details.similar_issues.drawer_opened', {
      organization,
      group_id: group.id,
      project_id: project.id,
    });
    openDrawer(() => <LazyLoad LazyComponent={LazySimilarIssuesDrawer} group={group} />, {
      drawerKey: 'similar-issues-drawer',
      ariaLabel: t('Similar Issues'),
      shouldCloseOnInteractOutside: () => false,
      onClose: () => {
        void setDrawerQuery(null, {history: 'replace'});
      },
      shouldCloseOnLocationChange: nextLocation =>
        shouldCloseIssueDrawer({drawer: IssueDrawer.SIMILAR_ISSUES, nextLocation}),
    });
  }, [openDrawer, group, project, setDrawerQuery, organization]);

  return {openSimilarIssuesDrawer};
}
