import {Fragment} from 'react';
import {parseAsStringLiteral, useQueryState} from 'nuqs';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {makeReplaysPathname} from 'sentry/utils/replays/pathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  getIssuePathname,
  getSessionTelemetryPathname,
} from 'sentry/views/explore/sessions/urls';

import {UserClassifierHistory} from './userClassifiers';
import {
  useUserDetail,
  useUserTimeline,
  type UserDetail,
  type UserTimelineEntry,
} from './usersApi';
import {UserSessions} from './userSessions';
import {UsersOverTimeChart} from './usersStats';

const TABS = ['sessions', 'timeline', 'classifiers', 'issues'] as const;
type UserTab = (typeof TABS)[number];

const STATUS_MARKER_IDS = new Set(['crashed', 'errored', 'anr', 'unhandled']);

/**
 * One user: their headline numbers and activity, who they are, and their
 * sessions, timeline and issues.
 */
export function UserDetailContent({userId}: {userId: string}) {
  const detail = useUserDetail(userId);
  const [tab, setTab] = useQueryState(
    'tab',
    parseAsStringLiteral(TABS).withDefault('sessions')
  );

  return (
    <Stack gap="lg">
      <UserHeadline detail={detail.data} isPending={detail.isPending} />
      <Grid columns={{zero: '1fr', lg: 'minmax(0, 1fr) 300px'}} gap="lg" align="stretch">
        <UsersOverTimeChart
          title={t('Activity')}
          labels={{
            users: t('Sessions'),
            affected: t('Unhealthy sessions'),
            crashed: t('Crashed sessions'),
          }}
          points={detail.data?.activity ?? []}
          interval={detail.data?.interval ?? 3600}
          isPending={detail.isPending}
          error={detail.error}
        />
        <WhoIsThis detail={detail.data} isPending={detail.isPending} />
      </Grid>
      <Tabs<UserTab> aria-label={t('User data')} value={tab} onChange={setTab} size="sm">
        {({TabList}) => (
          <TabList variant="floating">
            <TabList.Item key="sessions">{t('Sessions')}</TabList.Item>
            <TabList.Item key="timeline">{t('Timeline')}</TabList.Item>
            <TabList.Item key="classifiers">{t('Classifiers')}</TabList.Item>
            <TabList.Item key="issues">
              {detail.data ? t('Issues (%s)', detail.data.issues.length) : t('Issues')}
            </TabList.Item>
          </TabList>
        )}
      </Tabs>
      {tab === 'sessions' && <UserSessions userId={userId} />}
      {tab === 'timeline' && <UserTimeline userId={userId} />}
      {tab === 'classifiers' && <UserClassifierHistory userId={userId} />}
      {tab === 'issues' && (
        <UserIssues detail={detail.data} isPending={detail.isPending} />
      )}
    </Stack>
  );
}

function Stat({
  label,
  value,
  variant,
}: {
  label: string;
  value: React.ReactNode;
  variant?: 'danger' | 'warning' | 'muted';
}) {
  return (
    <Stack gap="2xs">
      <Text size="xs" variant="muted" bold uppercase>
        {label}
      </Text>
      <Text size="lg" bold tabular variant={variant}>
        {value}
      </Text>
    </Stack>
  );
}

function UserHeadline({
  detail,
  isPending,
}: {
  detail: UserDetail | undefined;
  isPending: boolean;
}) {
  if (isPending) {
    return <Placeholder height="64px" />;
  }
  if (!detail) {
    return (
      <Text variant="muted">
        {t('This user has no sessions or errors in this range.')}
      </Text>
    );
  }
  const markers = detail.markers.filter(marker => !STATUS_MARKER_IDS.has(marker.id));
  return (
    <Container
      padding="md lg"
      radius="md"
      borderColor="primary"
      background="primary"
      data-test-id="user-headline"
    >
      <Flex gap="2xl" wrap="wrap" align="center">
        <Stat label={t('Sessions')} value={formatAbbreviatedNumber(detail.sessions)} />
        <Stat
          label={t('Unhealthy')}
          value={formatAbbreviatedNumber(detail.unhealthy)}
          variant={detail.unhealthy > 0 ? 'warning' : 'muted'}
        />
        <Stat
          label={t('Crashed')}
          value={formatAbbreviatedNumber(detail.crashed)}
          variant={detail.crashed > 0 ? 'danger' : 'muted'}
        />
        <Stat
          label={t('Error events')}
          value={formatAbbreviatedNumber(detail.errors)}
          variant={detail.errors > 0 ? 'warning' : 'muted'}
        />
        <Stat label={t('Issues')} value={detail.issues.length} />
        <Stat
          label={t('First seen')}
          value={detail.firstSeen ? <TimeSince date={detail.firstSeen} /> : '—'}
        />
        <Stat
          label={t('Last seen')}
          value={detail.lastSeen ? <TimeSince date={detail.lastSeen} /> : '—'}
        />
        {(detail.isNew || markers.length > 0) && (
          <Flex gap="xs" wrap="wrap">
            {detail.isNew && <Tag variant="info">{t('New user')}</Tag>}
            {markers.map(marker => (
              <Tag key={marker.id} variant="promotion">
                {`${marker.name} · ${tn('%s session', '%s sessions', marker.sessions)}`}
              </Tag>
            ))}
          </Flex>
        )}
      </Flex>
    </Container>
  );
}

/**
 * The latest value of each attribute across the user's sessions and errors.
 */
function WhoIsThis({
  detail,
  isPending,
}: {
  detail: UserDetail | undefined;
  isPending: boolean;
}) {
  return (
    <Container
      padding="lg"
      radius="md"
      borderColor="primary"
      background="primary"
      height="100%"
      data-test-id="user-who"
    >
      <Stack gap="md">
        <Text bold>{t('Who is this')}</Text>
        {isPending ? (
          <LoadingIndicator mini />
        ) : !detail || detail.who.length === 0 ? (
          <Text variant="muted">{t('Nothing known about this user yet.')}</Text>
        ) : (
          <Grid columns="max-content minmax(0, 1fr)" gap="sm lg">
            {detail.who.map(attribute => (
              <Fragment key={attribute.key}>
                <Text variant="muted" size="sm">
                  {attribute.label}
                </Text>
                <Flex gap="xs" align="baseline" minWidth="0">
                  <Container minWidth="0" flexShrink={1}>
                    <Text size="sm" ellipsis>
                      {attribute.value}
                    </Text>
                  </Container>
                  {attribute.others > 0 && (
                    <InfoText
                      size="xs"
                      wrap="nowrap"
                      title={t(
                        'The latest of %s values this user had',
                        attribute.others + 1
                      )}
                    >
                      {t('+%s more', attribute.others)}
                    </InfoText>
                  )}
                </Flex>
              </Fragment>
            ))}
          </Grid>
        )}
      </Stack>
    </Container>
  );
}

const ISSUE_COLUMNS = [
  {key: 'issue', width: 'minmax(240px, 1fr)'},
  {key: 'events', width: '100px'},
];

function UserIssues({
  detail,
  isPending,
}: {
  detail: UserDetail | undefined;
  isPending: boolean;
}) {
  const organization = useOrganization();
  return (
    <Table
      columns={ISSUE_COLUMNS}
      data-test-id="user-issues"
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Issue')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Events')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {isPending ? (
        <Table.Loading />
      ) : !detail || detail.issues.length === 0 ? (
        <Table.Empty>
          <Text variant="muted">{t('No issues for this user in this range.')}</Text>
        </Table.Empty>
      ) : (
        detail.issues.map(issue => (
          <Table.Row key={issue.groupId}>
            <Table.RowCell>
              <Link to={getIssuePathname(organization.slug, issue.groupId)}>
                <Text ellipsis>{issue.title ?? t('Issue %s', issue.groupId)}</Text>
              </Link>
            </Table.RowCell>
            <Table.RowCell>
              <Text tabular>{formatAbbreviatedNumber(issue.events)}</Text>
            </Table.RowCell>
          </Table.Row>
        ))
      )}
    </Table>
  );
}

const TIMELINE_COLUMNS = [
  {key: 'when', width: '140px'},
  {key: 'kind', width: '110px'},
  {key: 'what', width: 'minmax(240px, 1fr)'},
  {key: 'links', width: '160px'},
];

const KIND_LABELS: Record<UserTimelineEntry['kind'], string> = {
  session: t('Session'),
  error: t('Error'),
  feedback: t('Feedback'),
  flag: t('Flag changed'),
};

function entryVariant(entry: UserTimelineEntry) {
  if (entry.kind === 'error') {
    return entry.level === 'fatal' ? 'danger' : 'warning';
  }
  if (entry.kind === 'feedback') {
    return 'info';
  }
  if (entry.kind === 'flag') {
    return 'promotion';
  }
  if (entry.status === 'crashed' || entry.status === 'abnormal') {
    return 'danger';
  }
  if (entry.status === 'errored' || entry.status === 'unhandled') {
    return 'warning';
  }
  return 'muted';
}

/**
 * Sessions, errors, feedback and flag changes, newest first.
 */
function UserTimeline({userId}: {userId: string}) {
  const organization = useOrganization();
  const timeline = useUserTimeline(userId);

  return (
    <Table
      columns={TIMELINE_COLUMNS}
      data-test-id="user-timeline"
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('When')}</Table.HeaderCell>
          <Table.HeaderCell>{t('What')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Details')}</Table.HeaderCell>
          <Table.HeaderCell>
            <span />
          </Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {timeline.isPending ? (
        <Table.Loading />
      ) : timeline.error ? (
        <Table.Error message={t("Could not load this user's timeline.")} />
      ) : (timeline.data ?? []).length === 0 ? (
        <Table.Empty>
          <Text variant="muted">{t('Nothing happened to this user in this range.')}</Text>
        </Table.Empty>
      ) : (
        (timeline.data ?? []).map((entry, index) => (
          <Table.Row key={`${entry.kind}-${entry.timestamp}-${index}`}>
            <Table.RowCell>
              <Text size="sm">
                <TimeSince date={entry.timestamp} />
              </Text>
            </Table.RowCell>
            <Table.RowCell>
              <Tag variant={entryVariant(entry)}>{KIND_LABELS[entry.kind]}</Tag>
            </Table.RowCell>
            <Table.RowCell>
              <Stack gap="2xs" minWidth="0">
                <Text ellipsis>{timelineTitle(entry)}</Text>
                {entry.detail && (
                  <Text size="xs" variant="muted" ellipsis>
                    {entry.detail}
                  </Text>
                )}
              </Stack>
            </Table.RowCell>
            <Table.RowCell>
              <Flex gap="sm">
                {entry.groupId !== null && (
                  <Link to={getIssuePathname(organization.slug, entry.groupId)}>
                    <Text size="sm">{t('Issue')}</Text>
                  </Link>
                )}
                {entry.sessionId && entry.kind !== 'flag' && (
                  <Link
                    to={getSessionTelemetryPathname(organization.slug, entry.sessionId)}
                  >
                    <Text size="sm">{t('Session')}</Text>
                  </Link>
                )}
                {entry.replayId && (
                  <LinkButton
                    size="zero"
                    variant="link"
                    to={makeReplaysPathname({
                      path: `/${entry.replayId.replaceAll('-', '')}/`,
                      organization,
                    })}
                  >
                    {t('Replay')}
                  </LinkButton>
                )}
              </Flex>
            </Table.RowCell>
          </Table.Row>
        ))
      )}
    </Table>
  );
}

const STATUS_LABELS: Record<string, string> = {
  ok: t('Healthy session'),
  exited: t('Healthy session'),
  errored: t('Session with errors'),
  crashed: t('Crashed session'),
  abnormal: t('Abnormal session'),
  unhandled: t('Unhandled error in session'),
};

function timelineTitle(entry: UserTimelineEntry) {
  if (entry.kind === 'session') {
    return STATUS_LABELS[entry.status ?? 'ok'] ?? entry.title;
  }
  if (entry.kind === 'flag') {
    return t('Flag %s', entry.title);
  }
  return entry.title || t('Untitled event');
}
