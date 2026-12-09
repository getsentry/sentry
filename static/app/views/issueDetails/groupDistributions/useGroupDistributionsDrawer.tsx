import {lazy, useCallback} from 'react';
import {useQueryStates} from 'nuqs';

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

import {distributionsDrawerQueryParsers} from './distributionsDrawerQuery';

const LazyGroupDistributionsDrawer = lazy(() =>
  import('sentry/views/issueDetails/groupDistributionsDrawer').then(m => ({
    default: m.GroupDistributionsDrawer,
  }))
);

// Cleared with the drawer when it closes.
const queryParsers = {...issueDrawerQueryParsers, ...distributionsDrawerQueryParsers};

/**
 * Shared tags and feature flags distributions drawer used by issue details.
 */
export function useGroupDistributionsDrawer({
  group,
  includeFeatureFlagsTab,
}: {
  group: Group;
  includeFeatureFlagsTab: boolean;
}) {
  const {openDrawer} = useDrawer();
  const [, setDrawerQuery] = useQueryStates(queryParsers);

  const openDistributionsDrawer = useCallback(() => {
    openDrawer(
      () => (
        <GroupIdProvider groupId={group.id}>
          <LazyLoad
            LazyComponent={LazyGroupDistributionsDrawer}
            group={group}
            includeFeatureFlagsTab={includeFeatureFlagsTab}
          />
        </GroupIdProvider>
      ),
      {
        ariaLabel: t('Distributions Drawer'),
        drawerKey: 'distributions-drawer',
        onClose: () => {
          void setDrawerQuery(null, {history: 'push'});
        },
        shouldCloseOnLocationChange: nextLocation =>
          shouldCloseIssueDrawer({drawer: IssueDrawer.DISTRIBUTIONS, nextLocation}),
      }
    );
  }, [openDrawer, group, includeFeatureFlagsTab, setDrawerQuery]);

  return {openDistributionsDrawer};
}
