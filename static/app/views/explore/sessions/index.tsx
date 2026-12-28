import {Outlet, useLocation} from 'react-router';

import {FeatureBadge} from '@sentry/scraps/badge';
import {Container, Stack} from '@sentry/scraps/layout';
import {LinkTabs} from '@sentry/scraps/tabs';

import {Feature} from 'sentry/components/acl/feature';
import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {NoAccess} from 'sentry/components/noAccess';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

/**
 * Sessions keep 30 days of individual rows; older ranges read downsampled data.
 */
export const SESSIONS_MAX_PICKABLE_DAYS = 30;

export const SESSIONS_FEATURE = 'sessions-v2';

type SessionsTab = 'health' | 'usage';

/**
 * Health (is it working, for whom) and Usage (how much is it used): two views
 * of the same sessions, with the same filters.
 */
function SessionsTabs() {
  const organization = useOrganization();
  const location = useLocation();
  const base = normalizeUrl(`/organizations/${organization.slug}/explore/sessions/`);
  const value: SessionsTab = location.pathname.replace(/\/$/, '').endsWith('/usage')
    ? 'usage'
    : 'health';
  // Keep the page filters when switching; each view's own params stay behind.
  const params = new URLSearchParams(location.search);
  const kept = new URLSearchParams();
  for (const key of ['project', 'environment', 'statsPeriod', 'start', 'end', 'query']) {
    for (const item of params.getAll(key)) {
      kept.append(key, item);
    }
  }
  const search = kept.toString() ? `?${kept.toString()}` : '';
  return (
    <Container padding={{zero: 'md lg 0 lg', '3xl': 'lg xl 0 xl'}}>
      <LinkTabs aria-label={t('Sessions views')} value={value}>
        {({TabList}) => (
          <TabList>
            <TabList.Item key="health" to={`${base}${search}`} textValue={t('Health')}>
              {t('Health')}
            </TabList.Item>
            <TabList.Item
              key="usage"
              to={`${base}usage/${search}`}
              textValue={t('Usage')}
            >
              {t('Usage')}
            </TabList.Item>
          </TabList>
        )}
      </LinkTabs>
    </Container>
  );
}

export default function SessionsLayout() {
  const organization = useOrganization();
  return (
    <SentryDocumentTitle title={t('Sessions')} orgSlug={organization.slug}>
      <AnalyticsArea name="explore.sessions">
        <Feature
          features={[SESSIONS_FEATURE]}
          organization={organization}
          renderDisabled={NoAccess}
        >
          <Stack flex={1}>
            <TopBar.Slot
              name="breadcrumbs"
              title={{
                type: 'page-title',
                label: t('Sessions'),
                trailingActions: {type: 'badge', element: <FeatureBadge type="alpha" />},
              }}
            />
            <NoProjectMessage organization={organization}>
              <PageFiltersContainer maxPickableDays={SESSIONS_MAX_PICKABLE_DAYS}>
                <SessionsTabs />
                <Outlet />
              </PageFiltersContainer>
            </NoProjectMessage>
          </Stack>
        </Feature>
      </AnalyticsArea>
    </SentryDocumentTitle>
  );
}
