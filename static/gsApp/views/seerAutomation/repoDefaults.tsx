import {useEffect, useEffectEvent} from 'react';
import {useLocation, useNavigate} from 'react-router';

import {DrawerBody, DrawerHeader, useDrawer} from '@sentry/scraps/drawer';
import {Text} from '@sentry/scraps/text';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {RepoDefaultsForm} from 'sentry/components/seer/repoDefaults/repoDefaultsForm';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

export default function RepoDefaultsDrawer() {
  const {search} = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {openDrawer} = useDrawer();

  const returnToList = useEffectEvent(() => {
    navigate({pathname: `/settings/${organization.slug}/seer/repos/`, search});
  });

  useEffect(() => {
    openDrawer(
      () => (
        <AnalyticsArea name="repo-defaults">
          <DrawerHeader>
            <Text bold>{t('Default Code Review for New Repos')}</Text>
          </DrawerHeader>
          <DrawerBody>
            <RepoDefaultsForm organization={organization} />
          </DrawerBody>
        </AnalyticsArea>
      ),
      {
        ariaLabel: t('Default Code Review for New Repos'),
        drawerKey: 'repo-defaults-drawer',
        resizable: true,
        onClose: () => returnToList(),
      }
    );
  }, [openDrawer, organization]);

  return null;
}
