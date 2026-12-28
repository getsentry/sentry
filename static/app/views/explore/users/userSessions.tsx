import {Fragment, useState} from 'react';
import {IconChevron} from '@sentry/icons/chevron';
import {parseAsBoolean, parseAsString, useQueryStates} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Switch} from '@sentry/scraps/switch';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SessionRow} from 'sentry/views/explore/sessions/types';
import {getSessionTelemetryPathname} from 'sentry/views/explore/sessions/urls';

import {
  normalizeSessionId,
  sessionIdsFilter,
  useConversationClassifiers,
  useMarkerHits,
  useReplayRageClicks,
  useRouteSessionIds,
  useUserSessions,
} from './api';
import {RouteFilter} from './routeFilter';
import {getSessionFlags, type SessionFlag} from './sessionFlags';
import {SessionTimeline} from './sessionTimeline';

const COLUMNS = [
  {key: 'expand', width: '40px'},
  {key: 'started', width: '140px'},
  {key: 'session', width: 'minmax(180px, 1fr)'},
  {key: 'flags', width: 'minmax(220px, 2fr)'},
  {key: 'release', width: 'minmax(120px, 1fr)'},
  {key: 'duration', width: '100px'},
];

/**
 * A user's sessions, newest first, each with the flags that make it worth a
 * look. A row expands into the session's telemetry.
 */
export function UserSessions({userId}: {userId: string}) {
  const [{route, cursor, flagged}, setParams] = useQueryStates({
    route: parseAsString,
    cursor: parseAsString,
    flagged: parseAsBoolean.withDefault(false),
  });
  const routeSessions = useRouteSessionIds(route);
  const routeQuery =
    routeSessions.sessionIds && routeSessions.sessionIds.length > 0
      ? sessionIdsFilter(routeSessions.sessionIds)
      : '';
  const routeHasNoSessions = routeSessions.sessionIds?.length === 0;

  const result = useUserSessions({
    userId,
    query: routeQuery,
    cursor: cursor ?? undefined,
  });
  const sessions = routeHasNoSessions ? [] : (result.data?.json ?? []);

  // The routes this user's sessions visited, for the filter.
  const allSessions = useUserSessions({userId, query: '', cursor: undefined});
  const userSessionIds = (allSessions.data?.json ?? []).map(session => session.sessionId);

  const sessionIds = sessions.map(session => session.sessionId);
  const {hits: markerHits} = useMarkerHits(sessionIds);
  const rageClicks = useReplayRageClicks(
    sessions.flatMap(session => (session.replayId ? [session.replayId] : []))
  );
  const classifiers = useConversationClassifiers(
    sessions.flatMap(session => session.conversationIds)
  );

  const rows = sessions.map(session => ({
    session,
    flags: getSessionFlags({
      session,
      markers: markerHits.get(normalizeSessionId(session.sessionId)),
      rageClicks: session.replayId
        ? (rageClicks.get(session.replayId.replaceAll('-', '')) ?? 0)
        : 0,
      classifiers: session.conversationIds.flatMap(id => classifiers.get(id) ?? []),
    }),
  }));
  const flaggedCount = rows.filter(row => row.flags.length > 0).length;
  const visibleRows = flagged ? rows.filter(row => row.flags.length > 0) : rows;
  const isPending = routeSessions.isPending || (!routeHasNoSessions && result.isPending);

  return (
    <Stack gap="lg">
      <Flex gap="md" wrap="wrap" align="center">
        <RouteFilter
          route={route}
          userSessionIds={userSessionIds.length > 0 ? userSessionIds : undefined}
          onChange={value => setParams({route: value, cursor: null})}
        />
        <Flex as="label" gap="sm" align="center">
          <Switch
            checked={flagged}
            onChange={() => setParams({flagged: flagged ? null : true})}
          />
          <Text>{t('Flagged only')}</Text>
        </Flex>
        {!isPending && (
          <Text variant="muted">
            {tct('[flagged] of [total] sessions flagged', {
              flagged: flaggedCount,
              total: rows.length,
            })}
          </Text>
        )}
      </Flex>
      <Table columns={COLUMNS} data-test-id="user-sessions-table">
        <Table.HeaderRow>
          <Table.HeaderCell>
            <span />
          </Table.HeaderCell>
          <Table.HeaderCell>{t('Started')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Session')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Flags')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Release')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Duration')}</Table.HeaderCell>
        </Table.HeaderRow>
        {isPending ? (
          <Table.Empty>
            <LoadingIndicator />
          </Table.Empty>
        ) : result.error || routeSessions.error ? (
          <Table.Error message={t("Could not load this user's sessions.")} />
        ) : visibleRows.length === 0 ? (
          <Table.Empty>
            <Text variant="muted">
              {flagged
                ? t('No flagged sessions in this range.')
                : route
                  ? t('No sessions on %s in this range.', route)
                  : t('No sessions in this range.')}
            </Text>
          </Table.Empty>
        ) : (
          visibleRows.map(({session, flags}) => (
            <UserSessionRow key={session.sessionId} session={session} flags={flags} />
          ))
        )}
      </Table>
      <Pagination
        {...getPaginationProps(result.data?.headers.Link)}
        onCursor={newCursor => setParams({cursor: newCursor ?? null})}
      />
    </Stack>
  );
}

function UserSessionRow({session, flags}: {flags: SessionFlag[]; session: SessionRow}) {
  const organization = useOrganization();
  const [isExpanded, setIsExpanded] = useState(false);

  return (
    <Fragment>
      <Table.Row data-test-id="user-session-row">
        <Table.RowCell>
          <Button
            size="xs"
            variant="transparent"
            icon={<IconChevron direction={isExpanded ? 'down' : 'right'} size="xs" />}
            aria-label={
              isExpanded ? t('Hide session telemetry') : t('Show session telemetry')
            }
            aria-expanded={isExpanded}
            onClick={() => setIsExpanded(!isExpanded)}
          />
        </Table.RowCell>
        <Table.RowCell>
          <TimeSince date={session.startedAt} />
        </Table.RowCell>
        <Table.RowCell>
          <Stack gap="xs" minWidth="0">
            <Link
              to={getSessionTelemetryPathname(organization.slug, session.sessionId)}
              aria-label={t('Session %s', session.sessionId)}
            >
              <Text monospace ellipsis>
                {session.sessionId.slice(0, 8)}
              </Text>
            </Link>
            <Text size="xs" variant="muted" ellipsis>
              {[session.lifecycle, session.osName, session.browserName, session.country]
                .filter(Boolean)
                .join(' · ')}
            </Text>
          </Stack>
        </Table.RowCell>
        <Table.RowCell>
          <SessionFlags flags={flags} />
        </Table.RowCell>
        <Table.RowCell>
          <Text ellipsis>{session.release ?? '—'}</Text>
        </Table.RowCell>
        <Table.RowCell>
          {session.duration === null ? (
            <Text variant="muted">—</Text>
          ) : (
            <PerformanceDuration seconds={session.duration} abbreviation />
          )}
        </Table.RowCell>
      </Table.Row>
      {isExpanded && (
        <Table.FullWidthRow>
          <SessionTimeline sessionId={session.sessionId} session={session} compact />
        </Table.FullWidthRow>
      )}
    </Fragment>
  );
}

export function SessionFlags({flags}: {flags: SessionFlag[]}) {
  if (flags.length === 0) {
    return <Text variant="muted">{t('Healthy')}</Text>;
  }
  return (
    <Flex gap="xs" wrap="wrap" aria-label={t('Session flags')}>
      {flags.map(flag => (
        <Tag key={flag.key} variant={flag.variant}>
          {flag.label}
        </Tag>
      ))}
    </Flex>
  );
}
