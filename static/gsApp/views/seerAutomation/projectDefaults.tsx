import {useEffect, useEffectEvent} from 'react';
import {useLocation, useNavigate} from 'react-router';

import {DrawerBody, DrawerHeader, useDrawer} from '@sentry/scraps/drawer';
import {Text} from '@sentry/scraps/text';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ProjectDefaultsForm} from 'sentry/components/seer/projectDefaults/projectDefaultsForm';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

export default function ProjectDefaultsDrawer() {
  const {search} = useLocation();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {openDrawer} = useDrawer();

  const returnToList = useEffectEvent(() => {
    navigate({pathname: `/settings/${organization.slug}/seer/projects/`, search});
  });

  useEffect(() => {
    openDrawer(
      () => (
        <AnalyticsArea name="project-defaults">
          <DrawerHeader>
            <Text bold>{t('Default Automations for New Projects')}</Text>
          </DrawerHeader>
          <DrawerBody>
            <ProjectDefaultsForm organization={organization} />
          </DrawerBody>
        </AnalyticsArea>
      ),
      {
        ariaLabel: t('Default Automations for New Projects'),
        drawerKey: 'project-defaults-drawer',
        resizable: true,
        onClose: () => returnToList(),
      }
    );
  }, [openDrawer, organization]);

  return null;
}
