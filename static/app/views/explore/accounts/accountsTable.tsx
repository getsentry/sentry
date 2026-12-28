import {useTheme} from '@emotion/react';

import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import {t, tn} from 'sentry/locale';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getAccountPathname, type AccountRow, type AccountStatus} from './api';

const COLUMNS = [
  {key: 'account', width: 'minmax(160px, 2fr)'},
  {key: 'status', width: '110px'},
  {key: 'healthy', width: '120px'},
  {key: 'baseline', width: '130px'},
  {key: 'vsAll', width: '120px'},
  {key: 'sessions', width: '110px'},
  {key: 'problems', width: '130px'},
  {key: 'markers', width: 'minmax(120px, 1.5fr)'},
  {key: 'trend', width: '120px'},
];

const SPARKLINE_TOOLTIP = {appendToBody: true};

const STATUS_LABELS: Record<AccountStatus, string> = {
  degraded: t('Degraded'),
  struggling: t('Struggling'),
  new: t('New'),
  healthy: t('Healthy'),
};

const STATUS_DESCRIPTIONS: Record<AccountStatus, string> = {
  degraded: t('Significantly less healthy than its own previous 7 days.'),
  struggling: t('Significantly less healthy than every other account.'),
  new: t('No sessions in its previous 7 days to compare with.'),
  healthy: t('In line with its own baseline and with the other accounts.'),
};

export function StatusTag({status}: {status: AccountStatus}) {
  const variant =
    status === 'degraded'
      ? 'danger'
      : status === 'struggling'
        ? 'warning'
        : status === 'new'
          ? 'info'
          : 'muted';
  return (
    <Tag variant={variant} title={STATUS_DESCRIPTIONS[status]}>
      {STATUS_LABELS[status]}
    </Tag>
  );
}

export function percent(value: number | null) {
  return value === null ? '—' : formatPercentage(value, 1);
}

/**
 * A change in points, signed: `-3.2 pts`.
 */
export function points(value: number | null) {
  if (value === null) {
    return null;
  }
  const rounded = (value * 100).toFixed(1);
  return t('%s pts', value > 0 ? `+${rounded}` : rounded);
}

function Delta({value}: {value: number | null}) {
  const label = points(value);
  if (label === null) {
    return <Text variant="muted">—</Text>;
  }
  const variant = value! <= -0.02 ? 'danger' : value! >= 0.02 ? 'success' : 'muted';
  return (
    <Text size="sm" tabular variant={variant}>
      {label}
    </Text>
  );
}

interface AccountsTableProps {
  accountKey: string;
  accounts: AccountRow[];
  error: Error | null;
  isPending: boolean;
}

/**
 * Customer accounts ranked by how much trouble they're having.
 */
export function AccountsTable({
  accounts,
  accountKey,
  isPending,
  error,
}: AccountsTableProps) {
  return (
    <Table columns={COLUMNS} density="compressed" data-test-id="accounts-table">
      <Table.HeaderRow>
        <Table.HeaderCell>{t('Account (%s)', accountKey)}</Table.HeaderCell>
        <Table.HeaderCell>{t('Status')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Healthy')}</Table.HeaderCell>
        <Table.HeaderCell>
          <InfoText title={t('Change in healthy sessions against its previous 7 days.')}>
            {t('vs. last week')}
          </InfoText>
        </Table.HeaderCell>
        <Table.HeaderCell>
          <InfoText title={t('Its healthy sessions against every other account’s.')}>
            {t('vs. all')}
          </InfoText>
        </Table.HeaderCell>
        <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Problems')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Health markers')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Trend')}</Table.HeaderCell>
      </Table.HeaderRow>
      {isPending ? (
        <Table.Loading />
      ) : error ? (
        <Table.Error message={t('Could not load the accounts.')} />
      ) : accounts.length === 0 ? (
        <Table.Empty>
          <Text variant="muted">
            {t(
              'No sessions carry %s in this range. Set it as a session attribute to see accounts here.',
              accountKey
            )}
          </Text>
        </Table.Empty>
      ) : (
        accounts.map(account => (
          <AccountTableRow
            key={account.account}
            account={account}
            accountKey={accountKey}
          />
        ))
      )}
    </Table>
  );
}

function AccountTableRow({
  account,
  accountKey,
}: {
  account: AccountRow;
  accountKey: string;
}) {
  const organization = useOrganization();
  const theme = useTheme();
  const to = {
    pathname: getAccountPathname(organization.slug, account.account),
    query: {key: accountKey},
  };
  return (
    <Table.Row data-test-id="accounts-table-row">
      <Table.RowCell>
        <Stack gap="2xs" minWidth="0">
          <Link to={to}>
            <Text ellipsis>{account.name ?? account.account}</Text>
          </Link>
          <Flex gap="xs" align="center" minWidth="0">
            {account.name ? (
              <Text size="xs" variant="muted" ellipsis>
                {account.account}
              </Text>
            ) : null}
            {account.plan ? <Tag variant="muted">{account.plan}</Tag> : null}
          </Flex>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <StatusTag status={account.status} />
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="2xs">
          <Text tabular>{percent(account.healthyRate)}</Text>
          <Text size="xs" variant="muted" tabular>
            {t('%s crash-free', percent(account.crashFreeRate))}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="2xs">
          <Delta value={account.change} />
          <Text size="xs" variant="muted" tabular>
            {account.baselineHealthyRate === null
              ? t('no baseline')
              : t('was %s', percent(account.baselineHealthyRate))}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="2xs">
          <Delta value={account.vsAll} />
          <Text size="xs" variant="muted" tabular>
            {t('all %s', percent(account.allHealthyRate))}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="2xs">
          <Text tabular>{formatAbbreviatedNumber(account.sessions)}</Text>
          <Text size="xs" variant="muted" tabular>
            {tn('%s user', '%s users', account.users)}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <Stack gap="2xs">
          <Text size="sm" tabular>
            {tn('%s unhealthy session', '%s unhealthy sessions', account.unhealthy)}
          </Text>
          <Text size="xs" variant="muted" tabular>
            {[
              account.crashed > 0 ? tn('%s crash', '%s crashes', account.crashed) : null,
              account.errors > 0 ? tn('%s error', '%s errors', account.errors) : null,
              account.unhealthy > 0
                ? tn('%s user affected', '%s users affected', account.affectedUsers)
                : null,
            ]
              .filter(Boolean)
              .join(' · ') || t('No problems')}
          </Text>
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        {account.markers.length === 0 ? (
          <Text variant="muted">—</Text>
        ) : (
          <Flex gap="xs" wrap="wrap" aria-label={t('Health markers tripped')}>
            {account.markers.slice(0, 3).map(marker => (
              <Tag key={marker.id} variant="promotion">
                {t('%s · %s', marker.name, marker.sessions)}
              </Tag>
            ))}
          </Flex>
        )}
      </Table.RowCell>
      <Table.RowCell>
        {account.trend.length > 0 ? (
          <Container width="100%" maxWidth="110px" data-test-id="account-trend">
            <MiniBarChart
              height={28}
              hideDelay={50}
              tooltip={SPARKLINE_TOOLTIP}
              yAxisMax={100}
              colors={[
                account.status === 'healthy' || account.status === 'new'
                  ? theme.tokens.dataviz.semantic.accent
                  : theme.tokens.dataviz.semantic.bad,
              ]}
              series={[
                {
                  seriesName: t('Healthy sessions %'),
                  data: account.trend.map((value, index) => ({
                    name: String(index),
                    value: value === null ? 0 : Math.round(value * 1000) / 10,
                  })),
                },
              ]}
            />
          </Container>
        ) : (
          <Text variant="muted">—</Text>
        )}
      </Table.RowCell>
    </Table.Row>
  );
}
