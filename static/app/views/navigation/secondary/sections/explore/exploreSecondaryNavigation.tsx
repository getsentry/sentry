import {Fragment} from 'react';
import {IconBuilding} from '@sentry/icons/building';
import {IconGroup} from '@sentry/icons/group';
import {IconTimer} from '@sentry/icons/timer';

import {Feature} from 'sentry/components/acl/feature';
import {t} from 'sentry/locale';
import {EXPLORE_AGENTS_SUB_PATH} from 'sentry/utils/url/conversationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  MAX_STARRED_SAVED_QUERIES_IN_NAV,
  useGetSavedQueries,
  getSavedQueryDatasetLabel,
  isExploreSavedQuery,
} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {
  getInvestigationsPath,
  useInvestigationsEnabled,
} from 'sentry/views/investigations/utils';
import {SecondaryNavigation} from 'sentry/views/navigation/secondary/components';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {
  getAutomationsPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';

import {ExploreSavedQueryNavigationItems} from './exploreSavedQueryNavigationItems';

function ExploreSecondaryNavigationImpl() {
  const organization = useOrganization();

  const baseUrl = `/organizations/${organization.slug}/explore`;
  // Seer tabs live here until Seer primary nav release.
  const showSeerTabs = !organization.features.includes('seer-primary-nav');
  const automationsEnabled = useAutomationsEnabled() && showSeerTabs;
  const investigationsEnabled = useInvestigationsEnabled() && showSeerTabs;
  const automationsPath = getAutomationsPath(organization.slug);
  const investigationsPath = getInvestigationsPath(organization.slug);

  const {data: starredQueries} = useGetSavedQueries({
    starred: true,
    perPage: MAX_STARRED_SAVED_QUERIES_IN_NAV,
  });

  // Mirrors the <Feature> gates below so the reported nav items match what's
  // actually rendered — including any beta/new/alpha badge shown on them.
  // `to` disambiguates items that can share a label (e.g. "Errors" from both
  // the explore-errors and discover-basic branches) but point elsewhere.
  const navItems: Array<{label: string; to: string; badge?: 'new' | 'beta' | 'alpha'}> =
    [];
  if (organization.features.includes('visibility-explore-view')) {
    navItems.push({label: 'Traces', to: `${baseUrl}/traces/`});
  }
  if (organization.features.includes('ourlogs-enabled')) {
    navItems.push({label: 'Logs', to: `${baseUrl}/logs/`});
  }
  if (organization.features.includes('tracemetrics-enabled')) {
    navItems.push({label: 'Metrics', to: `${baseUrl}/metrics/`});
  }
  if (organization.features.includes('explore-errors')) {
    navItems.push({label: 'Errors', badge: 'alpha', to: `${baseUrl}/errors-v2/`});
  }
  if (organization.features.includes('discover-basic')) {
    navItems.push({label: 'Errors', to: `${baseUrl}/errors/`});
  }
  if (organization.features.includes('profiling')) {
    navItems.push({label: 'Profiles', to: `${baseUrl}/profiles/`});
  }
  if (organization.features.includes('session-replay-ui')) {
    navItems.push({label: 'Replays', to: `${baseUrl}/replays/`});
  }
  if (organization.features.includes('sessions-v2')) {
    navItems.push({label: 'Sessions', badge: 'alpha', to: `${baseUrl}/sessions/`});
    navItems.push({label: 'Users', badge: 'alpha', to: `${baseUrl}/users/`});
    navItems.push({label: 'Accounts', badge: 'alpha', to: `${baseUrl}/accounts/`});
  }
  navItems.push({label: 'Releases', to: `${baseUrl}/releases/`});
  navItems.push({
    label: 'Agents',
    badge: 'new',
    to: `${baseUrl}/${EXPLORE_AGENTS_SUB_PATH}/`,
  });
  if (automationsEnabled) {
    navItems.push({label: 'Automations', badge: 'alpha', to: automationsPath});
  }
  if (investigationsEnabled) {
    navItems.push({label: 'Investigations', badge: 'alpha', to: investigationsPath});
  }
  if (organization.features.includes('explore-saved-formulas')) {
    navItems.push({
      label: 'Saved Formulas',
      badge: 'alpha',
      to: `${baseUrl}/saved-formulas/`,
    });
  }

  useLLMContext({
    contextHint:
      'The Explore secondary nav panel — data-type shortcuts (Traces, Logs, ' +
      'Metrics, ...), some behind a beta/new/alpha badge, plus the starred ' +
      'saved queries list.',
    navItems,
    starredQueries: (starredQueries ?? []).map(query => ({
      id: query.id,
      name: query.name,
      dataset: isExploreSavedQuery(query)
        ? getSavedQueryDatasetLabel(query.dataset)
        : 'Errors',
      queryType: query.queryType,
    })),
  });

  const header = (
    <SecondaryNavigation.Header>
      <SecondaryNavigation.HeaderTitle>{t('Explore')}</SecondaryNavigation.HeaderTitle>
    </SecondaryNavigation.Header>
  );
  const mainTabs = [
    {
      id: 'explore-main',
      label: t('Explore'),
      content: (
        <SecondaryNavigation.Section id="explore-main">
          <SecondaryNavigation.List>
            <Feature features={['visibility-explore-view']}>
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/traces/`}
                  analyticsItemName="explore_traces"
                >
                  {t('Traces')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature features="ourlogs-enabled">
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/logs/`}
                  analyticsItemName="explore_logs"
                >
                  {t('Logs')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature features="tracemetrics-enabled">
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/metrics/`}
                  analyticsItemName="explore_metrics"
                >
                  {t('Metrics')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature features="organizations:explore-errors">
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/errors-v2/`}
                  activeTo={`${baseUrl}/errors-v2/`}
                  analyticsItemName="explore_errors"
                  leadingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                >
                  {t('Errors')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature
              features="discover-basic"
              overrideName="feature-disabled:discover2-sidebar-item"
            >
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/errors/`}
                  activeTo={`${baseUrl}/errors/`}
                  analyticsItemName="explore_discover"
                >
                  {t('Errors')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature
              features="profiling"
              overrideName="feature-disabled:profiling-sidebar-item"
            >
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/profiles/`}
                  analyticsItemName="explore_profiles"
                >
                  {t('Profiles')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature
              features="session-replay-ui"
              overrideName="feature-disabled:replay-sidebar-item"
            >
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={`${baseUrl}/replays/`}
                  analyticsItemName="explore_replays"
                >
                  {t('Replays')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            </Feature>
            <Feature features="organizations:sessions-v2">
              <Fragment>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/sessions/`}
                    analyticsItemName="explore_sessions"
                    leadingItems={<IconTimer />}
                    trailingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                  >
                    {t('Sessions')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/users/`}
                    analyticsItemName="explore_users"
                    leadingItems={<IconGroup />}
                    trailingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                  >
                    {t('Users')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
                <SecondaryNavigation.ListItem>
                  <SecondaryNavigation.Link
                    to={`${baseUrl}/accounts/`}
                    analyticsItemName="explore_accounts"
                    leadingItems={<IconBuilding />}
                    trailingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                  >
                    {t('Accounts')}
                  </SecondaryNavigation.Link>
                </SecondaryNavigation.ListItem>
              </Fragment>
            </Feature>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                to={`${baseUrl}/releases/`}
                activeTo={[
                  `${baseUrl}/releases/`,
                  `/organizations/${organization.slug}/preprod/`,
                ]}
                analyticsItemName="explore_releases"
              >
                {t('Releases')}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            <SecondaryNavigation.ListItem>
              <SecondaryNavigation.Link
                // TODO: Remove once query performance is improved - defaults to 24h to avoid slow loads
                to={{
                  pathname: `${baseUrl}/${EXPLORE_AGENTS_SUB_PATH}/`,
                  search: '?statsPeriod=24h&referrer=sidebar',
                }}
                analyticsItemName="explore_conversations"
                leadingItems={<SecondaryNavigation.FeatureBadge type="new" />}
              >
                {t('Agents')}
              </SecondaryNavigation.Link>
            </SecondaryNavigation.ListItem>
            {automationsEnabled && (
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={automationsPath}
                  analyticsItemName="explore_automations"
                  leadingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                >
                  {t('Automations')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            )}
            {investigationsEnabled && (
              <SecondaryNavigation.ListItem>
                <SecondaryNavigation.Link
                  to={investigationsPath}
                  analyticsItemName="explore_investigations"
                  leadingItems={<SecondaryNavigation.FeatureBadge type="alpha" />}
                >
                  {t('Investigations')}
                </SecondaryNavigation.Link>
              </SecondaryNavigation.ListItem>
            )}
          </SecondaryNavigation.List>
        </SecondaryNavigation.Section>
      ),
    },
  ];

  return (
    <Fragment>
      {header}
      <Feature features={['visibility-explore-view']}>
        {({hasFeature}) => (
          <SecondaryNavigation.Body
            tabs={[
              ...mainTabs,
              hasFeature && {
                id: 'explore-saved-queries',
                label: t('Saved Queries'),
                content: (
                  <Fragment>
                    <SecondaryNavigation.Section id="explore-saved-queries">
                      <SecondaryNavigation.List>
                        <SecondaryNavigation.ListItem>
                          <SecondaryNavigation.Link to={`${baseUrl}/saved-queries/`}>
                            {t('Saved Queries')}
                          </SecondaryNavigation.Link>
                        </SecondaryNavigation.ListItem>
                        <Feature features="organizations:explore-saved-formulas">
                          <SecondaryNavigation.ListItem>
                            <SecondaryNavigation.Link
                              to={`${baseUrl}/saved-formulas/`}
                              analyticsItemName="explore_saved_formulas"
                              leadingItems={
                                <SecondaryNavigation.FeatureBadge type="alpha" />
                              }
                            >
                              {t('Saved Formulas')}
                            </SecondaryNavigation.Link>
                          </SecondaryNavigation.ListItem>
                        </Feature>
                      </SecondaryNavigation.List>
                    </SecondaryNavigation.Section>
                    {starredQueries && starredQueries.length > 0 && (
                      <Fragment>
                        <SecondaryNavigation.Separator />
                        <SecondaryNavigation.Section
                          id="explore-starred-queries"
                          title={t('Starred Queries')}
                        >
                          <ExploreSavedQueryNavigationItems queries={starredQueries} />
                        </SecondaryNavigation.Section>
                      </Fragment>
                    )}
                  </Fragment>
                ),
              },
            ]}
          />
        )}
      </Feature>
    </Fragment>
  );
}

export const ExploreSecondaryNavigation = registerLLMContext(
  'navigation',
  ExploreSecondaryNavigationImpl
);
