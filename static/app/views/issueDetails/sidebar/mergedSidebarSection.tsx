import {Flex} from '@sentry/scraps/layout';

import * as SidebarSection from 'sentry/components/sidebarSection';
import {t} from 'sentry/locale';
import {useLocation} from 'sentry/utils/useLocation';
import {makeIssueDrawerLocation} from 'sentry/views/issueDetails/issueDrawer';
import {IssueDrawer} from 'sentry/views/issueDetails/types';

import {ViewButton} from './viewButton';

export function MergedIssuesSidebarSection() {
  const location = useLocation();

  return (
    <Flex justify="between" align="center">
      <SidebarSection.Title variant="primary" style={{margin: 0}}>
        {t('Merged Issues')}
      </SidebarSection.Title>
      <ViewButton
        aria-label={t('View Merged Issues')}
        to={makeIssueDrawerLocation({drawer: IssueDrawer.MERGED, location})}
        replace
        preventScrollReset
      >
        {t('View')}
      </ViewButton>
    </Flex>
  );
}
