import {Fragment, useState} from 'react';
import {useTheme} from '@emotion/react';
import {IconChevron} from '@sentry/icons/chevron';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tn} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getUserPathname} from 'sentry/views/explore/sessions/urls';

import type {UserListRow} from './usersApi';
import {UserSessionsPreview} from './userSessionsPreview';

const COLUMNS = [
  {key: 'expand', width: '40px'},
  {key: 'user', width: 'minmax(140px, 2fr)'},
  {key: 'lastSeen', width: '110px'},
  {key: 'sessions', width: '80px'},
  {key: 'problems', width: '120px'},
  {key: 'markers', width: 'minmax(100px, 1.5fr)'},
  {key: 'release', width: 'minmax(100px, 1.2fr)'},
  {key: 'activity', width: '120px'},
];

const SPARKLINE_TOOLTIP = {appendToBody: true};

interface UsersTableProps {
  error: Error | null;
  isFiltered: boolean;
  isPending: boolean;
  users: UserListRow[];
}

/**
 * Users ranked by what went wrong for them, each expandable into their latest
 * and most problematic sessions.
 */
export function UsersTable({users, isPending, error, isFiltered}: UsersTableProps) {
  return (
    <Table
      columns={COLUMNS}
      density="compressed"
      data-test-id="users-table"
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>
            <span />
          </Table.HeaderCell>
          <Table.HeaderCell>{t('User')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Last seen')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Problems')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Health markers')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Release')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Activity')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {isPending ? (
        <Table.Loading />
      ) : error ? (
        <Table.Error message={t('Could not load the users.')} />
      ) : users.length === 0 ? (
        <Table.Empty>
          <Text variant="muted">
            {isFiltered
              ? t('No users match this search in this range.')
              : t('No users with sessions in this range.')}
          </Text>
        </Table.Empty>
      ) : (
        users.map(user => <UserRow key={user.userId} user={user} />)
      )}
    </Table>
  );
}

/**
 * Markers that restate a status the table already counts.
 */
const STATUS_MARKER_IDS = new Set(['crashed', 'errored', 'anr', 'unhandled']);

export function clientLabel(user: {
  browser: string | null;
  device: string | null;
  mcpClient: string | null;
  os: string | null;
  sdk: string | null;
}) {
  if (user.mcpClient) {
    return user.mcpClient;
  }
  const parts = [user.browser, user.os].filter(Boolean);
  if (parts.length > 0) {
    return parts.join(' · ');
  }
  return user.device ?? user.sdk ?? null;
}

function UserRow({user}: {user: UserListRow}) {
  const organization = useOrganization();
  const [isExpanded, setIsExpanded] = useState(false);
  const markers = user.markers.filter(marker => !STATUS_MARKER_IDS.has(marker.id));
  const client = clientLabel(user);
  const identity = user.email ?? user.username;

  return (
    <Fragment>
      <Table.Row data-test-id="users-table-row">
        <Table.RowCell>
          <Button
            size="xs"
            variant="transparent"
            icon={<IconChevron direction={isExpanded ? 'down' : 'right'} size="xs" />}
            aria-label={
              isExpanded
                ? t('Hide sessions of %s', user.userId)
                : t('Show sessions of %s', user.userId)
            }
            aria-expanded={isExpanded}
            onClick={() => setIsExpanded(!isExpanded)}
          />
        </Table.RowCell>
        <Table.RowCell>
          <Stack gap="2xs" minWidth="0">
            <Flex gap="sm" align="center" minWidth="0">
              <Link to={getUserPathname(organization.slug, user.userId)}>
                <Text ellipsis>{user.userId}</Text>
              </Link>
              {user.isNew && <Tag variant="info">{t('New')}</Tag>}
            </Flex>
            {identity && identity !== user.userId ? (
              <Text size="xs" variant="muted" ellipsis>
                {identity}
              </Text>
            ) : null}
          </Stack>
        </Table.RowCell>
        <Table.RowCell>
          {user.lastSeen === null ? (
            <Text variant="muted">—</Text>
          ) : (
            <Stack gap="2xs">
              <Text size="sm">
                <TimeSince date={user.lastSeen} />
              </Text>
              {user.firstSeen && (
                <Text size="xs" variant="muted">
                  <TimeSince date={user.firstSeen} suffix={t('first')} />
                </Text>
              )}
            </Stack>
          )}
        </Table.RowCell>
        <Table.RowCell>
          <Text tabular>{formatAbbreviatedNumber(user.sessions)}</Text>
        </Table.RowCell>
        <Table.RowCell>
          <Stack gap="2xs">
            <Flex gap="xs" align="center" wrap="wrap">
              <InfoText
                tabular
                title={tn(
                  '%s error event in %s issues',
                  '%s error events in %s issues',
                  user.errors,
                  user.issues
                )}
              >
                {tn('%s error', '%s errors', user.errors)}
              </InfoText>
              <Text size="xs" tabular variant={user.crashed > 0 ? 'danger' : 'muted'}>
                {tn('%s crash', '%s crashes', user.crashed)}
              </Text>
            </Flex>
            {user.unhealthy > 0 && (
              <Text size="xs" variant="muted" tabular>
                {t('%s unhealthy', user.unhealthy)}
              </Text>
            )}
          </Stack>
        </Table.RowCell>
        <Table.RowCell>
          {markers.length === 0 ? (
            <Text variant="muted">—</Text>
          ) : (
            <Flex gap="xs" wrap="wrap" aria-label={t('Health markers tripped')}>
              {markers.map(marker => (
                <Tag key={marker.id} variant="promotion">
                  {marker.sessions > 1
                    ? `${marker.name} ×${marker.sessions}`
                    : marker.name}
                </Tag>
              ))}
            </Flex>
          )}
        </Table.RowCell>
        <Table.RowCell>
          <Stack gap="2xs" minWidth="0">
            <Text ellipsis>{user.release ?? '—'}</Text>
            {user.releases > 1 && (
              <Text size="xs" variant="muted">
                {tn('%s release', '%s releases', user.releases)}
              </Text>
            )}
          </Stack>
        </Table.RowCell>
        <Table.RowCell>
          <ActivitySparkline activity={user.activity} />
        </Table.RowCell>
      </Table.Row>
      {isExpanded && (
        <Table.FullWidthRow>
          <UserSessionsPreview
            userId={user.userId}
            country={user.country}
            client={client}
          />
        </Table.FullWidthRow>
      )}
    </Fragment>
  );
}

function ActivitySparkline({activity}: {activity: number[]}) {
  const theme = useTheme();
  if (activity.length === 0) {
    return <Text variant="muted">—</Text>;
  }
  return (
    <Container width="100%" maxWidth="110px" data-test-id="user-activity">
      <MiniBarChart
        height={24}
        hideDelay={50}
        tooltip={SPARKLINE_TOOLTIP}
        colors={[theme.tokens.dataviz.semantic.accent]}
        yAxisMax={Math.max(1, ...activity)}
        series={[
          {
            seriesName: t('Sessions'),
            data: activity.map((value, index) => ({name: String(index), value})),
          },
        ]}
      />
    </Container>
  );
}
