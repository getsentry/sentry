import {lazy, useCallback} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';

import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import {GroupIdProvider} from 'sentry/views/issueDetails/groupIdContext';
import {
  issueDrawerQueryParsers,
  shouldCloseIssueDrawer,
} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

const LazyActivityDrawer = lazy(() =>
  import('sentry/views/issueDetails/sidebar/activityDrawer').then(m => ({
    default: m.ActivityDrawer,
  }))
);

// Cleared with the drawer when it closes.
const activityDrawerQueryParsers = {...issueDrawerQueryParsers, filter: parseAsString};

export function useIssueActivityDrawer({group}: {group: Group}) {
  const {openDrawer} = useDrawer();
  const [, setDrawerQuery] = useQueryStates(activityDrawerQueryParsers);

  const openIssueActivityDrawer = useCallback(() => {
    openDrawer(
      () => (
        <GroupIdProvider groupId={group.id}>
          <LazyLoad LazyComponent={LazyActivityDrawer} />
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
