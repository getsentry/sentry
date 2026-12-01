import {useCallback} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SimilarIssuesDrawer} from 'sentry/views/issueDetails/groupSimilarIssues/similarIssuesDrawer';
import {
  issueDrawerQueryParsers,
  shouldCloseIssueDrawer,
} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

// Cleared with the drawer when it closes.
const similarIssuesDrawerQueryParsers = {
  ...issueDrawerQueryParsers,
  cursor: parseAsString,
};

export function useSimilarIssuesDrawer({
  group,
  project,
}: {
  group: Group;
  project: Project;
}) {
  const {openDrawer} = useDrawer();
  const organization = useOrganization();
  const [, setDrawerQuery] = useQueryStates(similarIssuesDrawerQueryParsers);

  const openSimilarIssuesDrawer = useCallback(() => {
    trackAnalytics('issue_details.similar_issues.drawer_opened', {
      organization,
      group_id: group.id,
      project_id: project.id,
    });
    openDrawer(() => <SimilarIssuesDrawer group={group} />, {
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
