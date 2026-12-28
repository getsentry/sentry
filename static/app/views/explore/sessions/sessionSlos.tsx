import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {ProgressBar} from 'sentry/components/progressBar';
import {TableNoDataPanel} from 'sentry/components/tables/tableNoDataPanel';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {SessionHealthDetector} from 'sentry/types/workflowEngine/detectors';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {useOrganization} from 'sentry/utils/useOrganization';
import {describeSessionHealthDetector} from 'sentry/views/detectors/components/forms/sessionHealth/sessionHealthFormData';
import {makeMonitorDetailsPathname} from 'sentry/views/detectors/pathnames';

import {makeSessionHealthMonitorTarget} from './monitorLinks';

export interface SloCohortStatus {
  attainment: number;
  budgetConsumed: number;
  budgetRemaining: number;
  burnRates: Record<'1h' | '6h' | '3d', number | null>;
  cohort: string | null;
  met: boolean;
  rate: number;
  sessions: number;
}

export interface SessionSlo {
  cohorts: SloCohortStatus[];
  error: string | null;
  /**
   * When the monitor task last stored this status; null when never evaluated.
   */
  evaluatedAt: string | null;
  monitor: SessionHealthDetector;
}

export function useSessionSlos() {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  return useQuery({
    ...apiOptions.as<SessionSlo[]>()(
      '/organizations/$organizationIdOrSlug/sessions-v2/slos/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {project: selection.projects},
        staleTime: 60_000,
      }
    ),
    enabled: isReady,
  });
}

/**
 * A burn rate past this spends a 28-day budget in under two days.
 */
const FAST_BURN = 14.4;

function formatBurn(value: number | null) {
  return value === null ? '—' : t('%s×', value.toFixed(1));
}

function BudgetCell({cohort}: {cohort: SloCohortStatus}) {
  const remaining = Math.max(cohort.budgetRemaining, 0);
  return (
    <Stack gap="xs">
      <Flex gap="sm" align="center">
        {cohort.met ? (
          <Text tabular>{formatPercentage(remaining, 1)}</Text>
        ) : (
          <Tag variant="danger">{t('Exhausted')}</Tag>
        )}
        <Text size="xs" variant="muted">
          {cohort.budgetConsumed > 1
            ? t('%s× the budget spent', cohort.budgetConsumed.toFixed(1))
            : t('%s spent', formatPercentage(cohort.budgetConsumed, 1))}
        </Text>
      </Flex>
      <ProgressBar value={Math.min(remaining, 1) * 100} />
    </Stack>
  );
}

export function SloTable({slo}: {slo: SessionSlo}) {
  const groupBy = slo.monitor.config.groupBy;
  return (
    <Table
      columns={[
        {key: 'cohort', width: 'minmax(160px, 2fr)'},
        {key: 'attainment', width: 'minmax(110px, 1fr)'},
        {key: 'budget', width: 'minmax(160px, 1.5fr)'},
        {key: '1h', width: 'minmax(70px, 0.6fr)'},
        {key: '6h', width: 'minmax(70px, 0.6fr)'},
        {key: '3d', width: 'minmax(70px, 0.6fr)'},
        {key: 'sessions', width: 'minmax(90px, 0.8fr)'},
      ]}
      data-test-id={`session-slo-${slo.monitor.id}`}
    >
      <Table.HeaderRow>
        <Table.HeaderCell>{groupBy ?? t('Project')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Attainment')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Error budget left')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Burn 1h')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Burn 6h')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Burn 3d')}</Table.HeaderCell>
        <Table.HeaderCell>{t('Sessions')}</Table.HeaderCell>
      </Table.HeaderRow>
      {slo.cohorts.length === 0 ? (
        <TableNoDataPanel />
      ) : (
        slo.cohorts.map(cohort => (
          <Table.Row key={cohort.cohort ?? '__all__'}>
            <Table.RowCell>
              <Text ellipsis>{cohort.cohort ?? t('All sessions')}</Text>
            </Table.RowCell>
            <Table.RowCell>
              <Text tabular>{formatPercentage(cohort.attainment)}</Text>
            </Table.RowCell>
            <Table.RowCell>
              <BudgetCell cohort={cohort} />
            </Table.RowCell>
            {(['1h', '6h', '3d'] as const).map(burnWindow => {
              const burn = cohort.burnRates[burnWindow];
              return (
                <Table.RowCell key={burnWindow}>
                  <Text
                    variant={
                      burn !== null && burn >= FAST_BURN
                        ? 'danger'
                        : burn !== null && burn > 1
                          ? 'warning'
                          : undefined
                    }
                  >
                    {formatBurn(burn)}
                  </Text>
                </Table.RowCell>
              );
            })}
            <Table.RowCell>{cohort.sessions.toLocaleString()}</Table.RowCell>
          </Table.Row>
        ))
      )}
    </Table>
  );
}

function useNewSloTarget() {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const projectId = selection.projects.length === 1 ? selection.projects[0] : null;
  return makeSessionHealthMonitorTarget(
    organization,
    {mode: 'slo', metric: 'healthy_rate', objective: '99.5', name: t('Healthy sessions')},
    projectId
  );
}

/**
 * Session-based SLOs in full: each session health monitor of kind `slo`, its
 * objective, and per cohort the attainment, error budget left and burn rates.
 * The SLOs are monitors, so their alerts, issues and automations are the
 * workflow engine's.
 */
export function SessionSlosTables() {
  const organization = useOrganization();
  const {data, isPending, error} = useSessionSlos();
  const newSlo = useNewSloTarget();

  return (
    <Stack gap="lg" data-test-id="session-slos">
      <Flex justify="between" align="center" gap="md">
        <Text variant="muted">
          {t(
            'Objectives on healthy sessions or a health marker, per project or cohort. Each is a monitor: its burn-rate alerts create issues and run its alerts.'
          )}
        </Text>
        <LinkButton size="sm" variant="primary" to={newSlo}>
          {t('Create SLO')}
        </LinkButton>
      </Flex>
      {isPending ? (
        <LoadingIndicator />
      ) : error ? (
        <Text variant="danger">{t('Could not load the SLOs.')}</Text>
      ) : data.length === 0 ? (
        <Text variant="muted">{t('No session SLOs in these projects yet.')}</Text>
      ) : (
        data.map(slo => (
          <Stack key={slo.monitor.id} gap="sm">
            <Flex gap="md" align="baseline" wrap="wrap">
              <Link to={makeMonitorDetailsPathname(organization.slug, slo.monitor.id)}>
                <Text bold>{slo.monitor.name}</Text>
              </Link>
              <Text variant="muted" size="sm">
                {describeSessionHealthDetector(slo.monitor)}
              </Text>
              <Flex flex={1} />
              <Text variant="muted" size="xs">
                {slo.evaluatedAt
                  ? tct('Evaluated [ago]', {ago: <TimeSince date={slo.evaluatedAt} />})
                  : t('Not evaluated yet')}
              </Text>
            </Flex>
            {slo.error ? (
              <Text variant="danger">{slo.error}</Text>
            ) : (
              <SloTable slo={slo} />
            )}
          </Stack>
        ))
      )}
    </Stack>
  );
}
