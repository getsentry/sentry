import {Fragment} from 'react';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {
  flagGuardrailsOptions,
  guardrailWhere as where,
  useFlagGuardrails,
  type FlagGuardrail,
  type GuardrailArm,
  type GuardrailComparison,
  type GuardrailRollback,
} from 'sentry/components/featureFlags/flagGuardrails';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';

import {getSessionsPathname} from './urls';

export const PROVIDER_LABELS: Record<string, string> = {
  launchdarkly: 'LaunchDarkly',
  unleash: 'Unleash',
  statsig: 'Statsig',
  generic: t('Webhook'),
};

function formatP(value: number | null) {
  if (value === null) {
    return '—';
  }
  return value < 0.0001 ? '< 0.0001' : value.toPrecision(2);
}

function sessionsQuery(flag: string, value: string, comparison: GuardrailComparison) {
  const terms = [`release:${comparison.release}`, `flags.${flag}:${value}`];
  if (comparison.cohort) {
    terms.push(`${comparison.cohort[0]}:"${comparison.cohort[1]}"`);
  }
  return terms.join(' ');
}

function ShareCell({
  arm,
  flag,
  comparison,
  worse,
}: {
  arm: GuardrailArm;
  comparison: GuardrailComparison;
  flag: string;
  worse: boolean;
}) {
  const organization = useOrganization();
  return (
    <Stack gap="2xs">
      <Link
        to={{
          pathname: getSessionsPathname(organization.slug),
          query: {query: sessionsQuery(flag, arm.value, comparison), statsPeriod: '24h'},
        }}
      >
        <Text variant={worse ? 'danger' : undefined} bold={worse}>
          {formatPercentage(arm.badShare, 1)}
        </Text>
      </Link>
      <Text size="xs" variant="muted">
        {tct('[count] sessions', {count: arm.sessions.toLocaleString()})}
      </Text>
    </Stack>
  );
}

export function GuardrailComparisonTable({guardrail}: {guardrail: FlagGuardrail}) {
  const rows = guardrail.comparisons.filter(row => row.enoughSessions);
  const hidden = guardrail.comparisons.length - rows.length;
  const emptyMessage =
    guardrail.comparisons.length === 0
      ? t(
          'No flag-on and flag-off sessions overlap in the guardrail’s window. The rollout may have finished or not started.'
        )
      : t('No release has enough flag-on and flag-off sessions yet.');
  return (
    <Stack gap="sm">
      <Table
        aria-label={t('Flag-on against flag-off sessions')}
        columns={[
          {key: 'where', width: 'minmax(160px, 2fr)'},
          {key: 'on', width: 'minmax(90px, 1fr)'},
          {key: 'off', width: 'minmax(90px, 1fr)'},
          {key: 'excess', width: 'minmax(80px, 0.8fr)'},
          {key: 'z', width: 'minmax(110px, 1fr)'},
        ]}
        data-test-id={`flag-guardrail-${guardrail.monitor.id}`}
      >
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Release and cohort')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Flag on')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Flag off')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Difference')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Significance')}</Table.HeaderCell>
        </Table.HeaderRow>
        {rows.length === 0 ? (
          <Table.Empty>{emptyMessage}</Table.Empty>
        ) : (
          rows.map(row => (
            <Table.Row key={`${row.release}-${where(row)}`}>
              <Table.RowCell>
                <Stack gap="2xs">
                  <Text ellipsis bold={row.significant}>
                    {where(row)}
                  </Text>
                  <Text size="xs" variant="muted" ellipsis>
                    {tct('[release], [share] on', {
                      release: row.release,
                      share: formatPercentage(row.rolloutShare, 0),
                    })}
                  </Text>
                </Stack>
              </Table.RowCell>
              <Table.RowCell>
                <ShareCell
                  arm={row.treatment}
                  comparison={row}
                  flag={guardrail.flag}
                  worse={row.significant}
                />
              </Table.RowCell>
              <Table.RowCell>
                <ShareCell
                  arm={row.control}
                  comparison={row}
                  flag={guardrail.flag}
                  worse={false}
                />
              </Table.RowCell>
              <Table.RowCell>
                <Text variant={row.significant ? 'danger' : 'muted'}>
                  {row.excess >= 0 ? '+' : '−'}
                  {t('%s pts', Math.abs(row.excess * 100).toFixed(1))}
                </Text>
              </Table.RowCell>
              <Table.RowCell>
                <Stack gap="2xs">
                  <InfoText
                    variant={row.significant ? 'danger' : undefined}
                    title={t(
                      'Two-proportion z-test of the flag-on share against the flag-off share; p is one-sided.'
                    )}
                  >
                    {row.zScore === null ? '—' : t('z %s', row.zScore.toFixed(1))}
                  </InfoText>
                  <Text size="xs" variant="muted">
                    {t('p %s', formatP(row.pValue))}
                  </Text>
                </Stack>
              </Table.RowCell>
            </Table.Row>
          ))
        )}
      </Table>
      {hidden > 0 && (
        <Text size="xs" variant="muted">
          {t(
            '%s more with too few sessions in one arm to compare.',
            hidden.toLocaleString()
          )}
        </Text>
      )}
    </Stack>
  );
}

export function RollbackControl({guardrail}: {guardrail: FlagGuardrail}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {rollback} = guardrail;
  const {mutate, isPending} = useMutation({
    mutationFn: () =>
      fetchMutation<GuardrailRollback>({
        method: 'POST',
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/sessions-v2/flag-guardrails/$detectorId/rollback/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              detectorId: guardrail.monitor.id,
            },
          }
        ),
      }),
    onSuccess: result => {
      if (result.lastError) {
        toast.error(
          t('The flag provider answered %s.', result.lastError ?? t('an error'))
        );
      } else {
        toast.success(t('Asked the flag provider to turn %s off.', guardrail.flag));
      }
      queryClient.invalidateQueries({
        queryKey: flagGuardrailsOptions(organization.slug, guardrail.flag).queryKey,
      });
    },
    onError: () => toast.error(t('Could not reach the flag provider.')),
  });

  if (!rollback) {
    return (
      <Text size="sm" variant="muted">
        {t(
          'No rollback target: this guardrail opens issues, and its alerts run their actions.'
        )}
      </Text>
    );
  }
  const provider = PROVIDER_LABELS[rollback.provider] ?? rollback.provider;
  return (
    <Flex align="center" gap="md" wrap="wrap">
      <Text size="sm">
        {rollback.automatic
          ? tct('Turns the flag off through [provider] at high priority.', {provider})
          : tct('Rolls back through [provider] when you ask.', {provider})}
      </Text>
      {rollback.lastCalledAt && (
        <Text size="sm" variant={rollback.lastError ? 'danger' : 'muted'}>
          {tct('Last called [when]: [outcome]', {
            when: <DateTime date={rollback.lastCalledAt} />,
            outcome: rollback.lastError ?? t('HTTP %s', rollback.lastStatus ?? '—'),
          })}
        </Text>
      )}
      <Button size="xs" busy={isPending} onClick={() => mutate()}>
        {t('Roll back now')}
      </Button>
    </Flex>
  );
}

/**
 * Every guardrail of a flag, for the flag's details: flag-on against flag-off
 * sessions per release and cohort, the significance of each difference, and
 * where it rolls back to.
 */
export function FlagGuardrailsPanel({flag}: {flag: string}) {
  const organization = useOrganization();
  const {data, isPending, isError} = useFlagGuardrails(flag);
  if (!organization.features.includes('sessions-v2')) {
    return null;
  }
  if (isPending) {
    return <LoadingIndicator mini />;
  }
  if (isError || !data?.length) {
    return null;
  }
  return (
    <Stack gap="xl" data-test-id="flag-guardrails">
      {data.map(guardrail => (
        <Stack key={guardrail.monitor.id} gap="md">
          <Flex align="baseline" justify="between" gap="md" wrap="wrap">
            <Stack gap="2xs">
              <Text bold>
                <Link
                  to={makeMonitorDetailsPathname(organization.slug, guardrail.monitor.id)}
                >
                  {guardrail.monitor.name}
                </Link>
              </Text>
              <Text size="sm" variant="muted">
                {guardrail.rateName
                  ? tct(
                      '[rate] with the flag on against off, in the same release and cohort.',
                      {rate: guardrail.rateName}
                    )
                  : null}
              </Text>
            </Stack>
          </Flex>
          {guardrail.error ? (
            <Text variant="danger">{guardrail.error}</Text>
          ) : (
            <Fragment>
              <GuardrailComparisonTable guardrail={guardrail} />
              <RollbackControl guardrail={guardrail} />
            </Fragment>
          )}
        </Stack>
      ))}
    </Stack>
  );
}
