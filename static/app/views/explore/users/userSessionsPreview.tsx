import {IconPlay} from '@sentry/icons/play';
import {useQuery} from '@tanstack/react-query';

import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {normalizeDateTimeParams} from 'sentry/components/pageFilters/parse';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useHealthMarkers} from 'sentry/views/explore/sessions/api';
import type {HealthMarker, SessionRow} from 'sentry/views/explore/sessions/types';
import {
  getSessionTelemetryPathname,
  getUserPathname,
} from 'sentry/views/explore/sessions/urls';

import {getSessionFlags} from './sessionFlags';
import {SessionFlags} from './userSessions';

/**
 * How many sessions each list shows inline.
 */
export const PREVIEW_SESSIONS = 5;
// Parenthesised: the endpoint puts its user filter in front of this query.
const PROBLEM_QUERY =
  '(session.status:[errored,crashed,abnormal,unhandled] OR session.errors:>0)';

/**
 * How bad a session was: crashed, then abnormal or unhandled, then the most
 * errors, then the most markers tripped.
 */
export function sessionSeverity(session: SessionRow) {
  const status =
    {crashed: 4, abnormal: 3, unhandled: 2, errored: 1}[
      session.status as 'crashed' | 'abnormal' | 'unhandled' | 'errored'
    ] ?? 0;
  return status * 1000 + Math.min(session.errors, 99) * 10 + session.markers.length;
}

function useUserSessionsPage(userId: string, query: string, sort: string) {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionRow[]>()(
      '/organizations/$organizationIdOrSlug/users/$userId/sessions/',
      {
        path: {organizationIdOrSlug: organization.slug, userId},
        query: {
          project: selection.projects,
          environment: selection.environments,
          ...normalizeDateTimeParams(selection.datetime),
          query: query || undefined,
          sort,
          per_page: query ? 25 : PREVIEW_SESSIONS,
        },
        staleTime: 30_000,
      }
    ),
    enabled: isReady,
  });
}

/**
 * A user's latest sessions and their most problematic ones, side by side, as a
 * table row expands into them.
 */
export function UserSessionsPreview({
  userId,
  country,
  client,
}: {
  client: string | null;
  country: string | null;
  userId: string;
}) {
  const organization = useOrganization();
  const latest = useUserSessionsPage(userId, '', '-started');
  const problems = useUserSessionsPage(userId, PROBLEM_QUERY, '-errors');
  const {markers} = useHealthMarkers();

  const worst = (problems.data ?? [])
    .toSorted((a, b) => sessionSeverity(b) - sessionSeverity(a))
    .slice(0, PREVIEW_SESSIONS);

  return (
    <Container padding="md lg" background="secondary" width="100%">
      <Stack gap="md">
        <Flex gap="lg" wrap="wrap" data-test-id="user-preview-attributes">
          <Flex gap="xs" align="baseline">
            <Text size="xs" variant="muted">
              {t('Country')}
            </Text>
            <Text size="xs">{country ?? '—'}</Text>
          </Flex>
          <Flex gap="xs" align="baseline" minWidth="0">
            <Text size="xs" variant="muted">
              {t('Device / client')}
            </Text>
            <Text size="xs" ellipsis>
              {client ?? '—'}
            </Text>
          </Flex>
        </Flex>
        <Grid columns={{zero: '1fr', lg: '1fr 1fr'}} gap="lg">
          <SessionList
            title={t('Latest sessions')}
            sessions={latest.data ?? []}
            isPending={latest.isPending}
            error={latest.error}
            markers={markers}
            emptyMessage={t('No sessions in this range.')}
          />
          <SessionList
            title={t('Most problematic')}
            sessions={worst}
            isPending={problems.isPending}
            error={problems.error}
            markers={markers}
            emptyMessage={t('No unhealthy sessions in this range.')}
          />
        </Grid>
        <Flex justify="end">
          <LinkButton size="xs" to={getUserPathname(organization.slug, userId)}>
            {t('View all sessions')}
          </LinkButton>
        </Flex>
      </Stack>
    </Container>
  );
}

function SessionList({
  title,
  sessions,
  isPending,
  error,
  markers,
  emptyMessage,
}: {
  emptyMessage: string;
  error: Error | null;
  isPending: boolean;
  markers: HealthMarker[];
  sessions: SessionRow[];
  title: string;
}) {
  return (
    <Stack gap="sm" minWidth="0">
      <Text size="sm" bold variant="muted" uppercase>
        {title}
      </Text>
      {isPending ? (
        <LoadingIndicator mini />
      ) : error ? (
        <Text variant="danger">{t('Could not load these sessions.')}</Text>
      ) : sessions.length === 0 ? (
        <Text variant="muted">{emptyMessage}</Text>
      ) : (
        <Stack gap="xs">
          {sessions.map(session => (
            <SessionLine key={session.sessionId} session={session} markers={markers} />
          ))}
        </Stack>
      )}
    </Stack>
  );
}

function SessionLine({session, markers}: {markers: HealthMarker[]; session: SessionRow}) {
  const organization = useOrganization();
  const flags = getSessionFlags({
    session,
    markers: markers.filter(marker => session.markers.includes(marker.id)),
  });

  return (
    <Flex
      gap="md"
      align="center"
      padding="xs sm"
      radius="sm"
      background="primary"
      borderColor="secondary"
      data-test-id="user-session-preview"
    >
      <Container width="96px" flexShrink={0}>
        <Text size="sm">
          <TimeSince date={session.startedAt} />
        </Text>
      </Container>
      <Stack gap="2xs" flex={1} minWidth="0">
        <SessionFlags flags={flags} />
        <Text size="xs" variant="muted" ellipsis>
          {[
            session.release,
            session.duration === null ? null : (
              <PerformanceDuration key="d" seconds={session.duration} abbreviation />
            ),
            session.errorEventCount > 0
              ? tn('%s error event', '%s error events', session.errorEventCount)
              : null,
          ]
            .filter(Boolean)
            .flatMap((part, index) => (index === 0 ? [part] : [' · ', part]))}
        </Text>
      </Stack>
      <Flex gap="xs" flexShrink={0}>
        <Link
          to={getSessionTelemetryPathname(organization.slug, session.sessionId)}
          aria-label={t('Open timeline of session %s', session.sessionId.slice(0, 8))}
        >
          <Text size="sm">{t('Timeline')}</Text>
        </Link>
        {session.replayId && (
          <Link
            to={makeReplaysPathname({
              path: `/${session.replayId.replaceAll('-', '')}/`,
              organization,
            })}
            aria-label={t('Open replay of session %s', session.sessionId.slice(0, 8))}
          >
            <Flex as="span" gap="2xs" align="center">
              <IconPlay size="xs" />
              <Text size="sm">{t('Replay')}</Text>
            </Flex>
          </Link>
        )}
      </Flex>
    </Flex>
  );
}
