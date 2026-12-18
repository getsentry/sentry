import type {ReactNode} from 'react';
import {useQueries, useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {Timeline} from 'sentry/components/timeline';
import {t, tct} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {nearbyChanges} from 'sentry/views/investigations/anomaly';
import {buildChanges} from 'sentry/views/investigations/anomaly/anomalyDetails';
import {Changes, Spread} from 'sentry/views/investigations/anomaly/changes';
import {
  evaluationOptions,
  replayRetry,
} from 'sentry/views/investigations/anomaly/evaluation';
import {
  changeLabel,
  comparison,
  seriesName,
} from 'sentry/views/investigations/anomaly/format';
import type {Anomaly} from 'sentry/views/investigations/anomaly/types';
import {useInvestigationComments} from 'sentry/views/investigations/comments/useInvestigationComments';
import type {InvestigationDetail} from 'sentry/views/investigations/types';

type TimelineEvent = {
  at: string;
  source: 'detector' | 'investigation';
  title: ReactNode;
  detail?: ReactNode;
};

/**
 * The anomaly that triggered a detector investigation, at the top of its notebook: a
 * one line description, the service mesh, the correlated charts, and one timeline of
 * what the detector saw and what the investigation did.
 */
export function InvestigationAnomaly({
  details,
  investigation,
}: {
  details: ReactNode;
  investigation: InvestigationDetail;
}) {
  const {slug} = useOrganization();
  const {data: anomaly} = useQuery(
    apiOptions.as<Anomaly>()(
      '/organizations/$organizationIdOrSlug/anomaly-detection/anomaly/',
      {
        path: {organizationIdOrSlug: slug},
        query: {investigationId: investigation.id},
        staleTime: 30_000,
      }
    )
  );
  if (!anomaly) {
    return null;
  }
  return (
    <AnomalyBody anomaly={anomaly} details={details} investigation={investigation} />
  );
}

function AnomalyBody({
  anomaly,
  details,
  investigation,
}: {
  anomaly: Anomaly;
  details: ReactNode;
  investigation: InvestigationDetail;
}) {
  const {slug} = useOrganization();
  const project = useProjectFromId({project_id: anomaly.projectId});
  const {detectedAt, environment, evidence, urgency} = anomaly;
  const series =
    evidence.signal && evidence.signal !== 'new_issue' && evidence.metric
      ? {
          signal: evidence.signal,
          metric: evidence.metric,
          environment,
          dimensionValue: evidence.dimensionValue ?? '',
        }
      : null;
  const replay = useQuery(evaluationOptions(slug, anomaly, series));
  const nearby =
    replay.data && detectedAt
      ? nearbyChanges(replay.data, evidence.startedAt ?? detectedAt)
      : [];
  const comparisons = nearby.slice(0, 2);
  const results = useQueries({
    queries: comparisons.map(open => evaluationOptions(slug, anomaly, open.series)),
  });
  const {data: commentData} = useInvestigationComments(investigation.id, {
    shouldPoll: false,
  });

  const projectName = project?.slug ?? t('Project %s', anomaly.projectId);
  const service = environment ? `${projectName}/${environment}` : projectName;
  const values = comparison(evidence);
  const changes = buildChanges({
    anomaly,
    evaluation: replay.data,
    loading: replay.isLoading,
    refreshFailed: replay.isRefetchError,
    retry: replayRetry(replay),
    nearby: comparisons.map((open, i) => ({
      open,
      evaluation: results[i]?.data,
      loading: results[i]?.isLoading ?? false,
      refreshFailed: results[i]?.isRefetchError,
      retry: results[i] && replayRetry(results[i]),
    })),
  });

  const events: TimelineEvent[] = [];
  if (evidence.startedAt) {
    events.push({
      at: evidence.startedAt,
      source: 'detector',
      title: t('Change began: %s', seriesName(evidence)),
    });
  }
  changes.forEach((change, index) => {
    if (change.detectedAt) {
      events.push({
        at: change.detectedAt,
        source: 'detector',
        title:
          index === 0
            ? t('Anomaly detected: %s', change.name)
            : t('%s changed in the replay', change.name),
        detail: `${service} · ${change.label}`,
      });
    }
  });
  events.push({
    at: investigation.dateCreated,
    source: 'investigation',
    title: t('Investigation started'),
  });
  for (const request of investigation.actionRequests ?? []) {
    events.push({
      at: request.dateCreated,
      source: 'investigation',
      title: t('Suggested next step: %s', request.title),
    });
    if (request.dateApplied) {
      events.push({
        at: request.dateApplied,
        source: 'investigation',
        title: t('Applied: %s', request.title),
      });
    }
  }
  for (const comment of commentData?.json ?? []) {
    events.push({
      at: comment.dateCreated,
      source: 'investigation',
      title: t('%s commented', comment.author?.name ?? t('Someone')),
      detail: comment.body,
    });
  }
  if (investigation.workflowReport?.status === 'succeeded') {
    events.push({
      at: investigation.dateUpdated,
      source: 'investigation',
      title: t('Investigation completed'),
    });
  }
  events.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));

  return (
    <Stack gap="3xl">
      <Stack gap="sm">
        <Flex gap="md" align="center" wrap="wrap">
          <Heading as="h2" size="xl">
            {t('Anomaly')}
          </Heading>
          {urgency && (
            <Tag
              variant={
                urgency === 'high' ? 'danger' : urgency === 'medium' ? 'warning' : 'muted'
              }
            >
              {urgency}
            </Tag>
          )}
          {detectedAt && (
            <Text size="sm" variant="muted">
              {tct('Detected [date]', {date: <DateTime date={detectedAt} />})}
            </Text>
          )}
        </Flex>
        <Text>
          {`${service} · ${seriesName(evidence)}: `}
          <Text bold>{changeLabel(evidence)}</Text>
          {values && ` (${values})`}
        </Text>
      </Stack>
      <Spread anomaly={anomaly} changes={changes} service={service} />
      {evidence.signal !== 'new_issue' && (
        <Changes
          key={investigation.id}
          changes={changes}
          projectId={anomaly.projectId}
          series={series}
        />
      )}
      <Stack gap="lg">
        <Heading as="h2" size="xl">
          {t('Timeline')}
        </Heading>
        <Timeline.Container>
          {events.map((event, i) => (
            <Timeline.Item
              key={`${event.at}:${i}`}
              title={
                <Flex gap="sm" align="center" wrap="wrap">
                  <Text bold wordBreak="break-word">
                    {event.title}
                  </Text>
                  <Tag variant={event.source === 'detector' ? 'warning' : 'info'}>
                    {event.source === 'detector' ? t('Detector') : t('Investigation')}
                  </Tag>
                </Flex>
              }
              timestamp={<DateTime date={event.at} mode="time" />}
              icon={<Timeline.Dot />}
            >
              {event.detail && <Text wordBreak="break-word">{event.detail}</Text>}
            </Timeline.Item>
          ))}
          {details ? (
            <Timeline.Item
              title={
                <Flex gap="sm" align="center" wrap="wrap">
                  <Text bold>{t('Investigation details')}</Text>
                  <Tag variant="info">{t('Investigation')}</Tag>
                </Flex>
              }
              icon={<Timeline.Dot />}
            >
              <Stack gap="lg" minWidth={0}>
                {details}
              </Stack>
            </Timeline.Item>
          ) : null}
        </Timeline.Container>
      </Stack>
    </Stack>
  );
}
