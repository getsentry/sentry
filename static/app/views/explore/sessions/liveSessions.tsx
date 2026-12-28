import {Fragment, useEffect, useState} from 'react';
import {keyframes} from '@emotion/react';
import styled from '@emotion/styled';
import {IconPause} from '@sentry/icons/pause';
import {IconPlay} from '@sentry/icons/play';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {EmptyState} from '@sentry/scraps/emptyState';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {StatusIndicator} from '@sentry/scraps/statusIndicator';
import {Table} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';

import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct, tn} from 'sentry/locale';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {getSessionFlags} from 'sentry/views/explore/users/sessionFlags';

import {
  LIVE_REFRESH_MS,
  LIVE_WINDOWS,
  type LiveWindow,
  useHealthMarkers,
  useLiveSessions,
} from './api';
import type {LiveBreakdownRow, LiveSessionRow, LiveSessions} from './types';
import {getIssuePathname, getSessionTelemetryPathname, getUserPathname} from './urls';

const SPARKLINE_HEIGHT = 36;

/**
 * The healthy active sessions shown before "Show all", so the live panel stays
 * compact above the chart. Erroring sessions are always all shown.
 */
const COLLAPSED_ACTIVE_ROWS = 8;

const COLUMNS = [
  {key: 'session', width: 'minmax(140px, 1.2fr)'},
  {key: 'user', width: 'minmax(100px, 1fr)'},
  {key: 'release', width: 'minmax(90px, 1fr)'},
  {key: 'duration', width: 'max-content'},
  {key: 'errors', width: 'max-content'},
  {key: 'health', width: 'minmax(120px, 1.2fr)'},
  {key: 'activity', width: 'max-content'},
  {key: 'links', width: 'max-content'},
];

/**
 * Erroring sessions first, then the newest started. Stable between refreshes
 * (unlike last activity), so rows only move when a session starts, ends or
 * starts erroring.
 */
export function sortLiveSessions(sessions: readonly LiveSessionRow[]) {
  return sessions.toSorted(
    (a, b) =>
      Number(b.erroringNow) - Number(a.erroringNow) ||
      b.startedAt.localeCompare(a.startedAt) ||
      a.sessionId.localeCompare(b.sessionId)
  );
}

/**
 * The ids that weren't in the previous refresh, to ease them in. The first
 * render marks nothing new.
 */
function useNewIds(ids: readonly string[]) {
  const key = ids.join(',');
  const [state, setState] = useState<{fresh: ReadonlySet<string>; key: string | null}>({
    key: null,
    fresh: new Set(),
  });
  if (state.key !== key) {
    // Derived from the previous ids while rendering, rather than in an effect.
    const seen = state.key === null ? null : new Set(state.key.split(','));
    setState({
      key,
      fresh: seen === null ? new Set() : new Set(ids.filter(id => !seen.has(id))),
    });
  }
  return state.fresh;
}

interface LiveSessionsPanelProps {
  liveWindow: LiveWindow;
  onPausedChange: (paused: boolean) => void;
  onWindowChange: (liveWindow: LiveWindow) => void;
  paused: boolean;
  query: string;
}

/**
 * What is happening right now, on the Sessions page when its range ends now:
 * sessions not ended, updated in the last `liveWindow` minutes. Refreshes
 * every few seconds in place; the page's date range does not apply to it.
 */
export function LiveSessionsPanel({
  query,
  liveWindow,
  onWindowChange,
  paused,
  onPausedChange,
}: LiveSessionsPanelProps) {
  const {data, isPending, error, dataUpdatedAt} = useLiveSessions({
    query,
    liveWindow,
    paused,
  });

  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      data-test-id="live-sessions"
    >
      <Stack gap="lg">
        <Flex gap="md" align="center" wrap="wrap">
          <Text bold>{t('Active now')}</Text>
          <Text variant="muted" size="sm">
            {tct('Sessions not ended, updated in the last [window]', {
              window: tn('%s minute', '%s minutes', liveWindow),
            })}
          </Text>
          <Flex flex={1} />
          {dataUpdatedAt > 0 && <UpdatedAgo at={dataUpdatedAt} paused={paused} />}
          <CompactSelect
            size="xs"
            menuTitle={t('Active within')}
            trigger={triggerProps => (
              <OverlayTrigger.Button {...triggerProps}>
                {tct('Active within [window]', {
                  window: tn('%s minute', '%s minutes', liveWindow),
                })}
              </OverlayTrigger.Button>
            )}
            options={LIVE_WINDOWS.map(value => ({
              value,
              label: tn('%s minute', '%s minutes', value),
            }))}
            value={liveWindow}
            onChange={option => onWindowChange(option.value)}
          />
          <Button
            size="xs"
            icon={paused ? <IconPlay /> : <IconPause />}
            onClick={() => onPausedChange(!paused)}
          >
            {paused ? t('Resume') : t('Pause')}
          </Button>
        </Flex>
        {isPending ? (
          <LivePlaceholder />
        ) : error ? (
          <Text variant="danger">{t('Could not load the live sessions.')}</Text>
        ) : (
          <LiveContent live={data} />
        )}
      </Stack>
    </Container>
  );
}

export function LiveIndicator({paused}: {paused: boolean}) {
  return (
    <Flex gap="sm" align="center" data-test-id="live-indicator">
      <StatusIndicator
        variant={paused ? 'muted' : 'success'}
        animationIterationCount={paused ? 0 : 'infinite'}
        role="status"
        aria-label={paused ? t('Paused') : t('Live')}
      />
      <Text bold size="sm" variant={paused ? 'muted' : 'success'}>
        {paused ? t('Paused') : t('Live')}
      </Text>
    </Flex>
  );
}

function UpdatedAgo({at, paused}: {at: number; paused: boolean}) {
  const [now, setNow] = useState(at);
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1_000);
    return () => clearInterval(id);
  }, []);
  const seconds = Math.max(0, Math.round((now - at) / 1000));
  return (
    <InfoText
      variant="muted"
      size="xs"
      tabular
      title={
        paused
          ? t('Paused: resume to refresh')
          : t('Refreshes every %ss', LIVE_REFRESH_MS / 1000)
      }
    >
      {seconds < 2 ? t('Updated just now') : t('Updated %ss ago', seconds)}
    </InfoText>
  );
}

function LivePlaceholder() {
  return (
    <Stack gap="md">
      <Placeholder height="64px" />
      <Placeholder height="160px" />
    </Stack>
  );
}

function LiveContent({live}: {live: LiveSessions}) {
  const sessions = sortLiveSessions(live.sessions);
  const erroring = sessions.filter(session => session.erroringNow);
  const steady = sessions.filter(session => !session.erroringNow);
  const isQuiet = live.activeSessions === 0;
  const [showAll, setShowAll] = useState(false);
  const shownSteady = showAll ? steady : steady.slice(0, COLLAPSED_ACTIVE_ROWS);

  return (
    <Stack gap="lg">
      <ActiveNowHeadline live={live} />
      {isQuiet ? (
        <QuietState live={live} />
      ) : (
        <Fragment>
          <Grid columns={{zero: '1fr', md: '1fr 1fr 1fr'}} gap="md">
            <BreakdownCard
              title={t('By project')}
              rows={live.breakdowns.project}
              total={live.activeSessions}
              renderValue={value => <ProjectValue projectId={value} />}
            />
            <BreakdownCard
              title={t('By release')}
              rows={live.breakdowns.release}
              total={live.activeSessions}
              renderValue={(value, row) => (
                <ReleaseValue value={value} row={row} now={live.now} />
              )}
            />
            <BreakdownCard
              title={t('By environment')}
              rows={live.breakdowns.environment}
              total={live.activeSessions}
              renderValue={value => <Text ellipsis>{value ?? t('(none)')}</Text>}
            />
          </Grid>
          {erroring.length > 0 && (
            <Stack gap="sm" data-test-id="live-erroring">
              <Flex gap="sm" align="center">
                <Heading as="h4" size="md">
                  {t('Erroring now')}
                </Heading>
                <Tag variant="danger">{erroring.length}</Tag>
              </Flex>
              <LiveSessionsTable
                sessions={erroring}
                now={live.now}
                testId="live-erroring-table"
              />
            </Stack>
          )}
          <Stack gap="sm">
            <Flex gap="sm" align="baseline">
              <Text bold>{t('Active sessions')}</Text>
              {live.truncated && (
                <InfoText
                  size="sm"
                  variant="muted"
                  title={t(
                    'More sessions are active than are read at once; the newest are shown.'
                  )}
                >
                  {tn('Newest %s shown', 'Newest %s shown', live.sessions.length)}
                </InfoText>
              )}
            </Flex>
            <LiveSessionsTable
              sessions={shownSteady}
              now={live.now}
              testId="live-sessions-table"
              emptyMessage={t('Every active session is erroring.')}
            />
            {steady.length > COLLAPSED_ACTIVE_ROWS && (
              <Flex justify="center">
                <Button
                  size="xs"
                  variant="transparent"
                  onClick={() => setShowAll(!showAll)}
                >
                  {showAll
                    ? t('Show fewer')
                    : tn('Show all %s', 'Show all %s', steady.length)}
                </Button>
              </Flex>
            )}
          </Stack>
        </Fragment>
      )}
      {live.recentCrashes.length > 0 && (
        <Stack gap="sm">
          <Text bold>{t('Crashed in the last 15 minutes')}</Text>
          <LiveSessionsTable
            sessions={live.recentCrashes}
            now={live.now}
            ended
            testId="live-crashes-table"
          />
        </Stack>
      )}
    </Stack>
  );
}

/**
 * Nothing active: a calm state that still says when the last activity was,
 * from the last hour's series.
 */
function QuietState({live}: {live: LiveSessions}) {
  const lastActive = live.series.toReversed().find(([, count]) => count > 0);
  return (
    <EmptyState
      data-test-id="live-quiet"
      title={t('All quiet right now')}
      description={
        lastActive
          ? tct('The last session was active [ago]. This updates as sessions start.', {
              ago: <TimeSince date={lastActive[0] * 1000} />,
            })
          : t(
              'No session was active in the last hour. This updates as soon as one starts.'
            )
      }
    />
  );
}

/**
 * The live headline: active sessions with a per-minute sparkline, then active
 * users, sessions erroring now and recent crashes, in one compact row.
 */
function ActiveNowHeadline({live}: {live: LiveSessions}) {
  const theme = useResolvedTheme();
  const values = live.series.map(([, count]) => count);
  return (
    <Grid
      columns={{zero: '1fr 1fr', md: 'minmax(260px, 2fr) 1fr 1fr 1fr'}}
      gap="lg"
      align="center"
      data-test-id="live-headline"
    >
      <Flex gap="lg" align="center" minWidth="0">
        <Stack gap="2xs">
          <Text variant="muted" size="xs">
            {t('Sessions')}
          </Text>
          <Text size="2xl" bold tabular data-test-id="live-active-count">
            {live.activeSessions.toLocaleString()}
          </Text>
        </Stack>
        <Stack flex={1} minWidth="0" gap="2xs">
          {values.length === 0 ? (
            <Placeholder height={`${SPARKLINE_HEIGHT}px`} />
          ) : (
            <MiniBarChart
              height={SPARKLINE_HEIGHT}
              isGroupedByDate
              showTimeInTooltip
              hideDelay={50}
              tooltip={{appendToBody: true}}
              colors={[theme.tokens.dataviz.semantic.accent]}
              yAxisMax={Math.max(1, ...values)}
              series={[
                {
                  seriesName: t('Active sessions'),
                  data: live.series.map(([timestamp, count]) => ({
                    name: timestamp * 1000,
                    value: count,
                  })),
                },
              ]}
            />
          )}
          <Text variant="muted" size="xs">
            {t('Last hour, per minute')}
          </Text>
        </Stack>
      </Flex>
      <Stat
        label={t('Active users')}
        value={live.activeUsers}
        help={t('Distinct user ids among the active sessions.')}
      />
      <Stat
        label={t('Erroring now')}
        value={live.erroringSessions}
        variant={live.erroringSessions > 0 ? 'danger' : undefined}
        help={tn(
          'Active sessions with an error in the last minute.',
          'Active sessions with an error in the last %s minutes.',
          live.windowMinutes
        )}
      />
      <Stat
        label={t('Crashed, 15 min')}
        value={live.recentCrashCount}
        variant={live.recentCrashCount > 0 ? 'danger' : undefined}
        help={t('Sessions that ended crashed or abnormal in the last 15 minutes.')}
      />
    </Grid>
  );
}

function Stat({
  label,
  value,
  help,
  variant,
}: {
  help: string;
  label: string;
  value: number;
  variant?: 'danger';
}) {
  return (
    <Stack gap="2xs">
      <InfoText size="xs" variant="muted" title={help}>
        {label}
      </InfoText>
      <Text
        size="xl"
        bold
        tabular
        variant={variant ?? (value === 0 ? 'muted' : undefined)}
      >
        {value.toLocaleString()}
      </Text>
    </Stack>
  );
}

/**
 * Breakdowns show at most this many values; the rest are summed.
 */
const MAX_BREAKDOWN_ROWS = 5;

function BreakdownCard({
  title,
  rows,
  total,
  renderValue,
}: {
  renderValue: (value: string | null, row: LiveBreakdownRow) => React.ReactNode;
  rows: LiveBreakdownRow[];
  title: string;
  total: number;
}) {
  const shown = rows.slice(0, MAX_BREAKDOWN_ROWS);
  const rest = rows.slice(MAX_BREAKDOWN_ROWS).reduce((sum, row) => sum + row.sessions, 0);
  return (
    <Container padding="md lg" radius="md" borderColor="primary" background="primary">
      <Stack gap="sm">
        <Text bold size="sm">
          {title}
        </Text>
        {shown.length === 0 ? (
          <Text variant="muted" size="sm">
            {t('No active sessions')}
          </Text>
        ) : (
          <Grid
            columns="minmax(0, 1fr) max-content max-content"
            gap="xs md"
            align="center"
          >
            {shown.map(row => (
              <Fragment key={row.value ?? ''}>
                <Flex minWidth="0">{renderValue(row.value, row)}</Flex>
                <Text tabular size="sm">
                  {row.sessions}
                  {total > 0 && (
                    <Text as="span" variant="muted" size="xs">
                      {` ${Math.round((row.sessions / total) * 100)}%`}
                    </Text>
                  )}
                </Text>
                {row.erroring > 0 ? (
                  <Flex gap="xs" align="center">
                    <StatusIndicator variant="danger" animationIterationCount={1} />
                    <InfoText
                      size="xs"
                      variant="danger"
                      tabular
                      title={tn(
                        '%s session erroring now',
                        '%s sessions erroring now',
                        row.erroring
                      )}
                    >
                      {row.erroring}
                    </InfoText>
                  </Flex>
                ) : (
                  <span />
                )}
              </Fragment>
            ))}
            {rest > 0 && (
              <Fragment>
                <Text variant="muted" size="sm">
                  {t('Other')}
                </Text>
                <Text tabular size="sm" variant="muted">
                  {rest}
                </Text>
                <span />
              </Fragment>
            )}
          </Grid>
        )}
      </Stack>
    </Container>
  );
}

function ProjectValue({projectId}: {projectId: string | null}) {
  const {projects} = useProjects();
  const project = projects.find(item => item.id === projectId);
  if (!project) {
    return <Text ellipsis>{projectId ?? t('(none)')}</Text>;
  }
  return <ProjectBadge project={project} avatarSize={14} disableLink />;
}

/**
 * A release first seen this recently is marked new, to watch its adoption.
 */
const NEW_RELEASE_MS = 24 * 60 * 60 * 1000;

function ReleaseValue({
  value,
  row,
  now,
}: {
  now: string;
  row: LiveBreakdownRow;
  value: string | null;
}) {
  const isNew =
    row.firstSeen !== null &&
    new Date(now).getTime() - new Date(row.firstSeen).getTime() < NEW_RELEASE_MS;
  return (
    <Flex gap="xs" align="center" minWidth="0">
      <Text ellipsis>{value ?? t('(none)')}</Text>
      {isNew && (
        <Tag variant="info" title={t('First seen %s', row.firstSeen)}>
          {t('New')}
        </Tag>
      )}
    </Flex>
  );
}

function LiveSessionsTable({
  sessions,
  now,
  testId,
  ended = false,
  emptyMessage,
}: {
  now: string;
  sessions: LiveSessionRow[];
  testId: string;
  emptyMessage?: string;
  /**
   * The sessions have ended, so their duration stops at their last activity.
   */
  ended?: boolean;
}) {
  const {markers} = useHealthMarkers();
  const fresh = useNewIds(sessions.map(session => session.sessionId));
  return (
    <Table columns={COLUMNS} scrollable data-test-id={testId}>
      <Table.HeaderRow>
        <Table.HeaderCell>{t('Session')}</Table.HeaderCell>
        <Table.HeaderCell>{t('User')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Release')}</Table.HeaderCell>
        <Table.HeaderCell>{ended ? t('Duration') : t('So far')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Errors')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Health')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Last activity')}</Table.HeaderCell>
        <Table.HeaderCell>
          <span />
        </Table.HeaderCell>
      </Table.HeaderRow>
      {sessions.length === 0 ? (
        <Table.Empty>
          <Text variant="muted">
            {emptyMessage ?? t('No sessions are active right now.')}
          </Text>
        </Table.Empty>
      ) : (
        sessions.map(session => (
          <LiveSessionTableRow
            key={session.sessionId}
            session={session}
            isNew={fresh.has(session.sessionId)}
            now={ended ? session.lastActivityAt : now}
            markers={markers}
          />
        ))
      )}
    </Table>
  );
}

const easeIn = keyframes`
  from {
    opacity: 0;
    transform: translateY(-4px);
  }
  to {
    opacity: 1;
    transform: none;
  }
`;

/**
 * A row that appeared since the last refresh fades in; the rest stay put.
 */
const EaseInRow = styled(Table.Row, {shouldForwardProp: prop => prop !== 'isNew'})<{
  isNew: boolean;
}>`
  animation: ${p => (p.isNew ? easeIn : 'none')} 600ms ease-out;

  @media (prefers-reduced-motion: reduce) {
    animation: none;
  }
`;

function LiveSessionTableRow({
  session,
  now,
  markers,
  isNew,
}: {
  isNew: boolean;
  markers: ReturnType<typeof useHealthMarkers>['markers'];
  now: string;
  session: LiveSessionRow;
}) {
  const organization = useOrganization();
  const userLabel = session.user?.email ?? session.user?.username ?? session.user?.id;
  const client = [
    session.browserName,
    session.osName,
    session.mcpClientName,
    session.sdkName && !session.browserName && !session.osName ? session.sdkName : null,
  ]
    .filter(Boolean)
    .join(' · ');
  const startedMs = new Date(session.startedAt).getTime();
  const soFar = Math.max(0, (new Date(now).getTime() - startedMs) / 1000);
  const flags = getSessionFlags({
    session,
    markers: markers.filter(marker => session.markers.includes(marker.id)),
  });
  const errorCount = Math.max(session.errors, session.errorEventCount);
  const [firstIssue] = session.issueIds;

  return (
    <EaseInRow isNew={isNew} data-test-id="live-sessions-row">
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
            {[client, session.country].filter(Boolean).join(' · ') || '—'}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        {session.user?.id ? (
          <Link to={getUserPathname(organization.slug, session.user.id)}>
            <Text ellipsis>{userLabel}</Text>
          </Link>
        ) : (
          <Text variant="muted">—</Text>
        )}
      </Table.RowCell>
      <Table.RowCell>
        <Text ellipsis>{session.release ?? '—'}</Text>
      </Table.RowCell>
      <Table.RowCell>
        <Text tabular>
          <PerformanceDuration seconds={soFar} abbreviation />
        </Text>
      </Table.RowCell>
      <Table.RowCell>
        {errorCount === 0 ? (
          <Text variant="muted">0</Text>
        ) : firstIssue === undefined ? (
          <Text variant="danger">{errorCount}</Text>
        ) : (
          <Link to={getIssuePathname(organization.slug, firstIssue)}>
            <Text variant="danger">{errorCount}</Text>
          </Link>
        )}
      </Table.RowCell>
      <Table.RowCell>
        <Flex gap="xs" wrap="wrap">
          {session.erroringNow && <Tag variant="danger">{t('Erroring now')}</Tag>}
          {flags.length === 0 && !session.erroringNow ? (
            <Text variant="muted">{t('Healthy')}</Text>
          ) : (
            flags.map(flag => (
              <Tag key={flag.key} variant={flag.variant}>
                {flag.label}
              </Tag>
            ))
          )}
        </Flex>
      </Table.RowCell>
      <Table.RowCell>
        <TimeSince date={session.lastActivityAt} />
      </Table.RowCell>
      <Table.RowCell>
        {session.replayId ? (
          <Link to={makeReplaysPathname({path: `/${session.replayId}/`, organization})}>
            {t('Replay')}
          </Link>
        ) : (
          <span />
        )}
      </Table.RowCell>
    </EaseInRow>
  );
}
