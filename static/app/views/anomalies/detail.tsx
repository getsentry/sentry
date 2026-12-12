import {useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import * as Layout from 'sentry/components/layouts/thirds';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {Line} from 'sentry/views/dashboards/widgets/timeSeriesWidget/plottables/line';
import {TopBar} from 'sentry/views/navigation/topBar';
import {RouteError} from 'sentry/views/routeError';

import {AnomalyChart} from './anomalyChart';
import {
  ANOMALY_REFETCH_INTERVAL_MS,
  anomalyEvaluationQueryOptions,
  currentAnomaliesQueryOptions,
} from './api';
import {LineageDiagram} from './lineageDiagram';
import type {CurrentAnomaly, EvaluationResponse} from './types';
import {constantTimeSeries, findAnomaly, minutesToTimeSeries} from './utils';

interface TimelineEvent {
  label: string;
  time: string;
  detail?: string;
}

function buildTimeline(
  anomaly: CurrentAnomaly,
  evaluation: EvaluationResponse | undefined
): TimelineEvent[] {
  const events: TimelineEvent[] = [
    {
      time: anomaly.evidence.startedAt,
      label: t('Change started'),
      detail: t('%s change in %s', anomaly.evidence.changeType, anomaly.evidence.metric),
    },
    {
      time: anomaly.detectedAt,
      label: t('Anomaly detected'),
      detail: t('Urgency: %s', anomaly.urgency),
    },
  ];
  for (const minute of evaluation?.minutes ?? []) {
    if (minute.event) {
      events.push({
        time: minute.timestamp,
        label: t('Episode %s', minute.event),
        detail: t(
          '%s of %s minutes flagged',
          minute.quorumCount,
          evaluation?.quorumWindow ?? '-'
        ),
      });
    } else if (minute.flagged) {
      events.push({
        time: minute.timestamp,
        label: t('Minute flagged'),
        detail: t(
          'Actual %s, expected %s',
          minute.actual?.toFixed(1) ?? '-',
          minute.expected?.toFixed(1) ?? '-'
        ),
      });
    }
  }
  return events.toSorted(
    (a, b) => new Date(a.time).getTime() - new Date(b.time).getTime()
  );
}

function AnomalyDetailPage() {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {id: groupKey} = useParams<{id: string}>();

  const current = useQuery({
    ...currentAnomaliesQueryOptions(organization.slug),
    refetchInterval: ANOMALY_REFETCH_INTERVAL_MS,
  });
  const anomaly = findAnomaly(current.data?.anomalies ?? [], groupKey);

  const evaluation = useQuery({
    ...anomalyEvaluationQueryOptions(
      organization.slug,
      anomaly ?? {
        projectId: '',
        environment: '',
        detectedAt: '',
        evidence: {
          actual: null,
          changeType: '',
          confidence: null,
          dimensionValue: null,
          expected: null,
          metric: '',
          signal: '',
          startedAt: '',
        },
      }
    ),
    enabled: !!anomaly,
  });
  const result = evaluation.data;
  const minutes = result?.minutes ?? [];
  const projectName = (id: string) => projects.find(p => p.id === id)?.slug ?? id;

  if (current.isError) {
    return (
      <Stack flex={1} padding="2xl 3xl">
        <RouteError error={current.error} />
      </Stack>
    );
  }
  if (current.isPending) {
    return <LoadingIndicator />;
  }

  return (
    <SentryDocumentTitle title={t('Anomaly')} orgSlug={organization.slug}>
      <ErrorBoundary>
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: t('Anomalies')}}
        />
        <Layout.Body>
          <Layout.Main width="full">
            {anomaly ? (
              <Stack gap="2xl">
                <Stack gap="sm">
                  <Heading as="h2" size="xl">
                    {anomaly.title}
                  </Heading>
                  <Flex gap="sm" align="center" wrap="wrap">
                    <Tag variant="muted">{projectName(anomaly.projectId)}</Tag>
                    <Tag variant="muted">
                      {anomaly.environment || t('all environments')}
                    </Tag>
                    <Tag variant="warning">{anomaly.urgency}</Tag>
                    <Text size="sm" variant="muted">
                      {t('Detected')} <DateTime date={anomaly.detectedAt} />
                    </Text>
                  </Flex>
                </Stack>

                <Stack gap="md">
                  <Heading as="h3" size="lg">
                    {t('Service map')}
                  </Heading>
                  <LineageDiagram
                    anomaly={anomaly}
                    organizationSlug={organization.slug}
                    projectName={projectName}
                    related={current.data.anomalies}
                  />
                </Stack>

                <Stack gap="md">
                  <Heading as="h3" size="lg">
                    {t('Charts')}
                  </Heading>
                  {evaluation.isError ? (
                    <Text size="sm" variant="muted">
                      {t(
                        'No metric history is available to replay for this anomaly, so there are no charts.'
                      )}
                    </Text>
                  ) : null}
                  <AnomalyChart
                    title={t('Value against expected range')}
                    description={t('Replayed from stored metrics around the detection.')}
                    isLoading={evaluation.isPending}
                    plottables={
                      minutes.length === 0
                        ? []
                        : [
                            new Line(
                              minutesToTimeSeries(minutes, 'actual', m => m.actual),
                              {alias: t('Actual')}
                            ),
                            new Line(
                              minutesToTimeSeries(minutes, 'expected', m => m.expected),
                              {alias: t('Expected')}
                            ),
                            new Line(
                              minutesToTimeSeries(minutes, 'upper', m => m.upper),
                              {alias: t('Upper threshold')}
                            ),
                            new Line(
                              minutesToTimeSeries(minutes, 'lower', m => m.lower),
                              {alias: t('Lower threshold')}
                            ),
                          ]
                    }
                  />
                  <AnomalyChart
                    title={t('Deviation (z-score)')}
                    description={
                      result ? t('Threshold: %s', result.zscoreThreshold) : undefined
                    }
                    isLoading={evaluation.isPending}
                    plottables={
                      result
                        ? [
                            new Line(
                              minutesToTimeSeries(minutes, 'zscore', m => m.zscore),
                              {alias: t('z-score')}
                            ),
                            new Line(
                              constantTimeSeries(
                                minutes,
                                'threshold',
                                result.zscoreThreshold
                              ),
                              {alias: t('Threshold')}
                            ),
                          ]
                        : []
                    }
                  />
                  <AnomalyChart
                    title={t('Change ratio')}
                    description={
                      result ? t('Minimum change: %s', result.minChangeRatio) : undefined
                    }
                    isLoading={evaluation.isPending}
                    plottables={
                      result
                        ? [
                            new Line(
                              minutesToTimeSeries(minutes, 'ratio', m => m.ratio),
                              {alias: t('Ratio')}
                            ),
                            new Line(
                              constantTimeSeries(
                                minutes,
                                'minimum',
                                result.minChangeRatio
                              ),
                              {alias: t('Minimum change')}
                            ),
                          ]
                        : []
                    }
                  />
                </Stack>

                <Stack gap="md">
                  <Heading as="h3" size="lg">
                    {t('Timeline')}
                  </Heading>
                  <Stack gap="sm">
                    {buildTimeline(anomaly, result).map((event, index) => (
                      <Flex key={`${event.time}-${index}`} gap="lg" align="baseline">
                        <Text size="sm" variant="muted" tabular>
                          <DateTime date={event.time} />
                        </Text>
                        <Stack>
                          <Text bold>{event.label}</Text>
                          {event.detail ? (
                            <Text size="sm" variant="muted">
                              {event.detail}
                            </Text>
                          ) : null}
                        </Stack>
                      </Flex>
                    ))}
                  </Stack>
                </Stack>
              </Stack>
            ) : (
              <EmptyState
                title={t('This anomaly is no longer open')}
                description={t(
                  'The anomaly detection API only returns open anomalies, so closed ones can’t be shown.'
                )}
              />
            )}
          </Layout.Main>
        </Layout.Body>
      </ErrorBoundary>
    </SentryDocumentTitle>
  );
}

export default function AnomalyDetailView() {
  return (
    <AnalyticsArea name="anomalies.detail" overrideParent>
      <AnomalyDetailPage />
    </AnalyticsArea>
  );
}
