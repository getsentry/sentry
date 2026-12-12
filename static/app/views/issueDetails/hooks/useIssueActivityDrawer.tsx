import {useCallback} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';
import {
  issueDrawerQueryParsers,
  shouldCloseIssueDrawer,
} from 'sentry/views/issueDetails/issueDrawer';
import {ActivityDrawer} from 'sentry/views/issueDetails/sidebar/activityDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

// Cleared with the drawer when it closes.
const activityDrawerQueryParsers = {...issueDrawerQueryParsers, filter: parseAsString};

export function useIssueActivityDrawer({group}: {group: Group}) {
  const {openDrawer} = useDrawer();
  const [, setDrawerQuery] = useQueryStates(activityDrawerQueryParsers);

  const openIssueActivityDrawer = useCallback(() => {
    openDrawer(
      () => (
        <GroupIdProvider groupId={group.id}>
          <ActivityDrawer />
        </GroupIdProvider>
      ),
      {
        ariaLabel: t('Issue Activity'),
        drawerKey: 'issue-activity-drawer',
        onClose: () => {
          void setDrawerQuery(null, {history: 'replace'});
        },
        shouldCloseOnLocationChange: nextLocation =>
          shouldCloseIssueDrawer({drawer: IssueDrawer.ACTIVITY, nextLocation}),
      }
    );
  }, [openDrawer, setDrawerQuery, group.id]);

  return {openIssueActivityDrawer};
}
