import {FeatureBadge} from '@sentry/scraps/badge';
import {Stack} from '@sentry/scraps/layout';

import {Feature} from 'sentry/components/acl/feature';
import {AnalyticsArea} from 'sentry/components/analyticsArea';
import * as Layout from 'sentry/components/layouts/thirds';
import {NoAccess} from 'sentry/components/noAccess';
import {NoProjectMessage} from 'sentry/components/noProjectMessage';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {
  SESSIONS_FEATURE,
  SESSIONS_MAX_PICKABLE_DAYS,
} from 'sentry/views/explore/sessions';
import {TopBar} from 'sentry/views/navigation/topBar';

import {USERS_TITLE} from './common';
import {SessionPage} from './sessionPage';
import {UserPage} from './userPage';
import {UsersList} from './usersList';

/**
 * The Users page and the session telemetry view, served from one entry:
 * - `/explore/users/`: the users with sessions in range;
 * - `/explore/users/:userId/`: a user's sessions, flagged;
 * - `/explore/users/sessions/:sessionId/`: one session's telemetry.
 */
export default function UsersIndex() {
  const organization = useOrganization();
  const {userId, sessionId} = useParams<{sessionId?: string; userId?: string}>();

  return (
    <SentryDocumentTitle title={USERS_TITLE} orgSlug={organization.slug}>
      <AnalyticsArea name="explore.users">
        <Feature
          features={[SESSIONS_FEATURE]}
          organization={organization}
          renderDisabled={NoAccess}
        >
          <Stack flex={1}>
            <NoProjectMessage organization={organization}>
              {/* A link to one user or session must not reload last-used filters over its own. */}
              <PageFiltersContainer
                maxPickableDays={SESSIONS_MAX_PICKABLE_DAYS}
                skipLoadLastUsed={!!(userId || sessionId)}
              >
                {sessionId ? (
                  <SessionPage sessionId={sessionId} />
                ) : userId ? (
                  <UserPage userId={userId} />
                ) : (
                  <UsersLanding />
                )}
              </PageFiltersContainer>
            </NoProjectMessage>
          </Stack>
        </Feature>
      </AnalyticsArea>
    </SentryDocumentTitle>
  );
}

function UsersLanding() {
  return (
    <Layout.Body>
      <TopBar.Slot
        name="breadcrumbs"
        title={{
          type: 'page-title',
          label: USERS_TITLE,
          trailingActions: {type: 'badge', element: <FeatureBadge type="alpha" />},
        }}
      />
      <Layout.Main width="full">
        <UsersList />
      </Layout.Main>
    </Layout.Body>
  );
}
