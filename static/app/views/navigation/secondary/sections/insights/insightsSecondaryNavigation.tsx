import {Fragment} from 'react';

import {Badge} from '@sentry/scraps/badge';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Feature} from 'sentry/components/acl/feature';
import {t, tct} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorBasePathname} from 'sentry/views/detectors/pathnames';
import {
  AGENTS_LANDING_SUB_PATH,
  AGENTS_SIDEBAR_LABEL,
} from 'sentry/views/insights/pages/agents/settings';
import {
  BACKEND_LANDING_SUB_PATH,
  BACKEND_SIDEBAR_LABEL,
} from 'sentry/views/insights/pages/backend/settings';
import {DOMAIN_VIEW_BASE_URL} from 'sentry/views/insights/pages/domainViewBaseUrl';
import {
  FRONTEND_LANDING_SUB_PATH,
  FRONTEND_SIDEBAR_LABEL,
} from 'sentry/views/insights/pages/frontend/settings';
import {
  MCP_LANDING_SUB_PATH,
  MCP_SIDEBAR_LABEL,
} from 'sentry/views/insights/pages/mcp/settings';
import {
  MOBILE_LANDING_SUB_PATH,
  MOBILE_SIDEBAR_LABEL,
} from 'sentry/views/insights/pages/mobile/settings';
import {SecondaryNavigation} from 'sentry/views/navigation/secondary/components';
import {ProjectsNavigationItems} from 'sentry/views/navigation/secondary/sections/projects/starredProjectsList';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

function InsightsSecondaryNavigationImpl() {
  const organization = useOrganization();
  const baseUrl = `/organizations/${organization.slug}/${DOMAIN_VIEW_BASE_URL}`;

  const hasInsightsToDashboards = organization.features.includes(
    'insights-to-dashboards-ui-rollout'
  );
  const hasUptime = organization.features.includes('uptime');

  useLLMContext({
    contextHint:
      'The Insights secondary nav panel — domain shortcuts (Frontend, ' +
      'Backend, Mobile), an AI section (Agents, MCP), and Crons/Uptime, ' +
      'which redirect into Monitors and are labeled "Moved" here.',
    navItems: [
      {label: FRONTEND_SIDEBAR_LABEL},
      {label: BACKEND_SIDEBAR_LABEL},
      {label: MOBILE_SIDEBAR_LABEL},
      {label: AGENTS_SIDEBAR_LABEL, section: 'ai'},
      {label: MCP_SIDEBAR_LABEL, section: 'ai'},
      {label: 'Crons', movedTo: 'Monitors'},
      ...(hasUptime ? [{label: 'Uptime', movedTo: 'Monitors'}] : []),
    ],
    hasInsightsToDashboards,
  });

  const cronsMessage = t('Crons now live under Monitors.');
  const uptimeMessage = t('Uptime now lives under Monitors.');
  const header = (
    <SecondaryNavigation.Header>
      <SecondaryNavigation.HeaderTitle>{t('Insights')}</SecondaryNavigation.HeaderTitle>
    </SecondaryNavigation.Header>
  );
  const tabs = [
    {
      id: 'insights-main',
      label: t('Domains'),
      content: (
        <SecondaryNavigation.Section id="insights-main">
          <SecondaryNavigation.List>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/${FRONTEND_LANDING_SUB_PATH}/`}
                analyticsItemName="insights_frontend"
              >
                {FRONTEND_SIDEBAR_LABEL}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/${BACKEND_LANDING_SUB_PATH}/`}
                analyticsItemName="insights_backend"
              >
                {BACKEND_SIDEBAR_LABEL}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/${MOBILE_LANDING_SUB_PATH}/`}
                analyticsItemName="insights_mobile"
              >
                {MOBILE_SIDEBAR_LABEL}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
    {
      id: 'insights-ai',
      label: t('AI'),
      content: (
        <SecondaryNavigation.Section id="insights-ai" title={t('AI')}>
          <SecondaryNavigation.List>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/${AGENTS_LANDING_SUB_PATH}/`}
                analyticsItemName="insights_agents"
              >
                {AGENTS_SIDEBAR_LABEL}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/${MCP_LANDING_SUB_PATH}/`}
                analyticsItemName="insights_mcp"
              >
                {MCP_SIDEBAR_LABEL}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
    {
      id: 'insights-monitors',
      label: t('Monitors'),
      content: (
        <SecondaryNavigation.Section id="insights-monitors">
          <SecondaryNavigation.List>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${makeMonitorBasePathname(organization.slug)}crons/?insightsRedirect=true`}
                analyticsItemName="insights_crons"
                trailingItems={
                  <Tooltip
                    aria-label={cronsMessage}
                    title={
                      <Fragment>
                        <Text as="p">{cronsMessage}</Text>
                        <Text as="p">
                          {tct('See the [link:new Crons page here.]', {
                            link: (
                              <Link
                                to={`${makeMonitorBasePathname(organization.slug)}crons/`}
                              />
                            ),
                          })}
                        </Text>
                      </Fragment>
                    }
                  >
                    <Badge variant="muted">{t('Moved')}</Badge>
                  </Tooltip>
                }
              >
                {t('Crons')}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            <Feature features={['uptime']}>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${makeMonitorBasePathname(organization.slug)}uptime/?insightsRedirect=true`}
                  analyticsItemName="insights_uptime"
                  trailingItems={
                    <Tooltip
                      aria-label={uptimeMessage}
                      title={
                        <Fragment>
                          <Text as="p">{uptimeMessage}</Text>
                          <Text as="p">
                            {tct('See the [link:new Uptime page here.]', {
                              link: (
                                <Link
                                  to={`${makeMonitorBasePathname(organization.slug)}uptime/`}
                                />
                              ),
                            })}
                          </Text>
                        </Fragment>
                      }
                    >
                      <Badge variant="muted">{t('Moved')}</Badge>
                    </Tooltip>
                  }
                >
                  {t('Uptime')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
    !hasInsightsToDashboards && {
      id: 'insights-projects',
      label: t('Projects'),
      content: (
        <ProjectsNavigationItems
          allProjectsAnalyticsItemName="insights_projects_all"
          starredAnalyticsItemName="insights_project_starred"
        />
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

export const InsightsSecondaryNavigation = registerLLMContext(
  'navigation',
  InsightsSecondaryNavigationImpl
);
