import {Fragment} from 'react';

import {Feature} from 'sentry/components/acl/feature';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SecondaryNavigation} from 'sentry/views/navigation/secondary/components';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

function MonitorsSecondaryNavigationImpl() {
  const organization = useOrganization();
  const baseUrl = `/organizations/${organization.slug}/monitors`;
  const hasUptime = organization.features.includes('uptime');
  const hasMobileBuilds = organization.features.includes(
    'preprod-size-monitors-frontend'
  );

  useLLMContext({
    contextHint: 'The Monitors secondary nav panel.',
    monitorTypes: [
      'Error',
      'Metric',
      'Cron',
      ...(hasUptime ? ['Uptime'] : []),
      ...(hasMobileBuilds ? ['Mobile Build'] : []),
    ],
  });

  const header = (
    <SecondaryNavigation.Header>
      <SecondaryNavigation.HeaderTitle>{t('Monitors')}</SecondaryNavigation.HeaderTitle>
    </SecondaryNavigation.Header>
  );
  const tabs = [
    {
      id: 'monitors-views',
      label: t('Monitors'),
      content: (
        <Fragment>
          <SecondaryNavigation.Section id="monitors-views">
            <SecondaryNavigation.List>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/`}
                  end
                  analyticsItemName="monitors_all"
                >
                  {t('All Monitors')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/my-monitors/`}
                  analyticsItemName="monitors_my"
                >
                  {t('My Monitors')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </SecondaryNavigation.List>
          </SecondaryNavigation.Section>
          <SecondaryNavigation.Separator />
          <SecondaryNavigation.Section
            id="monitors-data-types"
            title={t('By Monitor Type')}
          >
            <SecondaryNavigation.List>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/errors/`}
                  analyticsItemName="monitors_errors"
                >
                  {t('Error')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/metrics/`}
                  analyticsItemName="monitors_metrics"
                >
                  {t('Metric')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/crons/`}
                  analyticsItemName="monitors_crons"
                >
                  {t('Cron')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
              <Feature features={['uptime']}>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/uptime/`}
                    analyticsItemName="monitors_uptime"
                  >
                    {t('Uptime')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
              </Feature>
              <Feature features={['organizations:preprod-size-monitors-frontend']}>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/mobile-builds/`}
                    analyticsItemName="monitors_mobile_builds"
                  >
                    {t('Mobile Build')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
              </Feature>
              <Feature features={['sessions-v2']}>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/session-health/`}
                    analyticsItemName="monitors_session_health"
                  >
                    {t('Session Health')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/session-slos/`}
                    analyticsItemName="monitors_session_slos"
                  >
                    {t('Session SLOs')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
              </Feature>
            </SecondaryNavigation.List>
          </SecondaryNavigation.Section>
        </Fragment>
      ),
    },
    {
      id: 'monitors-automations',
      label: t('Alerts'),
      content: (
        <SecondaryNavigation.Section id="monitors-automations">
          <SecondaryNavigation.List>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/alerts/`}
                analyticsItemName="monitors_automations"
              >
                {t('Alerts')}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
  ];

  return (
    <Fragment>
      {header}
      <SecondaryNavigation.Body tabs={tabs} />
    </Fragment>
  );
}

export const MonitorsSecondaryNavigation = registerLLMContext(
  'navigation',
  MonitorsSecondaryNavigationImpl
);
