import type {ReactNode} from 'react';
import {IconSeer} from '@sentry/icons/seer';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {DateTime} from '@sentry/scraps/dateTime';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {TimeSince} from 'sentry/components/timeSince';
import {t, tct, tn} from 'sentry/locale';
import type {Project} from 'sentry/types/project';

import {Assessment, NextSteps} from './assessment';
import {AnomalyBadges} from './badges';
import {Changes, InvestigationTimeline, Spread, type Change} from './changes';
import {anomalyTitle, changeLabel, describeEvidence, seriesName} from './format';
import {AffectedUsers} from './issues';
import type {Anomaly, EpisodeOpen, Evaluation, Series} from './types';

interface Props {
  anomaly: Anomaly;
  issues: ReactNode;
  loading: boolean;
  nearby: Array<
    Pick<Change, 'evaluation' | 'loading' | 'retry' | 'refreshFailed'> & {
      open: EpisodeOpen;
    }
  >;
  series: Series | null;
  additionalOpens?: EpisodeOpen[];
  evaluation?: Evaluation;
  project?: Project;
  refreshFailed?: boolean;
  retry?: () => void;
}

export function buildChanges({
  anomaly,
  evaluation,
  loading,
  nearby,
  refreshFailed,
  retry,
}: Pick<
  Props,
  'anomaly' | 'evaluation' | 'loading' | 'nearby' | 'refreshFailed' | 'retry'
>) {
  const {evidence, detectedAt} = anomaly;
  const name = seriesName(evidence);
  const label = changeLabel(evidence);
  const changes: Change[] = [
    {
      name,
      label,
      evaluation,
      loading,
      refreshFailed,
      retry,
      detectedAt,
      signal: evidence.signal,
      dimension: evidence.dimensionValue,
    },
  ];
  for (const {
    open,
    evaluation: other,
    loading: pending,
    retry: retryOther,
    refreshFailed: failed,
  } of nearby) {
    const minute = other?.minutes.find(
      point => Date.parse(point.timestamp) === Date.parse(open.timestamp)
    );
    changes.push({
      name: seriesName(open.series),
      label: changeLabel({
        metric: open.series.metric,
        changeType: open.changeType,
        actual: minute?.actual ?? null,
        expected: minute?.expected ?? null,
      }),
      evaluation: other,
      loading: pending,
      refreshFailed: failed,
      retry: retryOther,
      detectedAt: open.timestamp,
      signal: open.series.signal,
      dimension: open.series.dimensionValue,
    });
  }

  return changes;
}

export function AnomalyDetails({
  additionalOpens = [],
  anomaly,
  evaluation,
  issues,
  loading,
  nearby,
  project,
  refreshFailed,
  retry,
  series,
}: Props) {
  const {evidence, urgency, environment, isOpen, detectedAt} = anomaly;
  const startedAt = evidence.startedAt;
  const projectName = project?.slug ?? t('Project %s', anomaly.projectId);
  const service = environment ? `${projectName}/${environment}` : projectName;
  const name = seriesName(evidence);
  const status =
    anomaly.status ?? (isOpen === true ? 'open' : isOpen === false ? 'resolved' : null);
  const changes = buildChanges({
    anomaly,
    evaluation,
    loading,
    nearby,
    refreshFailed,
    retry,
  });

  return (
    <Stack
      gap="3xl"
      padding={{zero: 'lg', md: '2xl 3xl'}}
      maxWidth="1440px"
      width="100%"
      alignSelf="center"
      background="primary"
    >
      <Stack gap="sm">
        <Flex align="center" justify="between" gap="md">
          <Heading as="h1" size="2xl" wordBreak="break-word">
            {anomalyTitle(evidence, anomaly.title)}
          </Heading>
          {detectedAt && (
            <Text size="sm" variant="muted">
              {tct('Detected [date] · [elapsed]', {
                date: <DateTime date={detectedAt} />,
                elapsed: <TimeSince date={detectedAt} unitStyle="narrow" />,
              })}
            </Text>
          )}
        </Flex>
        <Flex align="center" justify="between" gap="md">
          <Text size="md" variant="muted" wordBreak="break-word">
            {describeEvidence(evidence, environment)}
          </Text>
          {project && (
            <Flex align="center" gap="sm" flexShrink={0}>
              <ProjectAvatar project={project} size={20} />
              <Text size="sm" variant="muted">
                {service}
              </Text>
            </Flex>
          )}
        </Flex>
        <Flex align="center" justify="between" gap="md" wrap="wrap">
          <AnomalyBadges status={status} urgency={urgency} />
          {anomaly.investigationId ? (
            <Tag variant="muted" icon={<IconSeer size="xs" />}>
              {anomaly.investigationId}
            </Tag>
          ) : (
            <Text size="sm" variant="muted">
              {t('No investigation')}
            </Text>
          )}
        </Flex>
      </Stack>
      <Grid
        columns={{zero: 'minmax(0, 1fr)', lg: 'minmax(0, 1.85fr) minmax(300px, 1fr)'}}
        areas={{
          zero: '"actions" "evidence" "issues"',
          lg: '"evidence actions" "evidence issues"',
        }}
        rows={{lg: 'auto 1fr'}}
        gap="3xl"
        align="start"
      >
        <Stack gap="3xl" minWidth={0} containerType="inline-size" area="evidence">
          <Stack gap="lg">
            <Heading as="h2" size="xl">
              {t('The anomaly')}
            </Heading>
            <Text density="comfortable" wordBreak="break-word">
              {startedAt
                ? tct('The detector first saw a change in [name] at [when].', {
                    name,
                    when: <DateTime date={startedAt} />,
                  })
                : t(
                    'The investigation recorded a change in %s without an onset time.',
                    name
                  )}{' '}
              {nearby.length > 0 &&
                tn(
                  'One other metric changed within five minutes in the replay. The changes may be unrelated.',
                  '%s other metrics changed within five minutes in the replay. The changes may be unrelated.',
                  nearby.length + additionalOpens.length
                )}
            </Text>
          </Stack>
          {anomaly.status === 'ruled_out' && (
            <Container
              background="secondary"
              radius="md"
              padding="md lg"
              borderColor="secondary"
            >
              <Text density="comfortable" variant="muted">
                {anomaly.reason === 'low_evidence'
                  ? t(
                      'The evaluator ruled this out: too few independent signals backed it, so it was never reported and no investigation was started.'
                    )
                  : t(
                      'The evaluator ruled this out: similar changes are routine for this series, so it was never reported and no investigation was started.'
                    )}
              </Text>
            </Container>
          )}
          <Spread
            anomaly={anomaly}
            changes={changes}
            service={service}
            additionalOpens={additionalOpens}
          />
          {evidence.signal === 'new_issue' ? (
            <AffectedUsers anomaly={anomaly} />
          ) : (
            <Changes
              key={anomaly.investigationId ?? anomaly.eventId}
              changes={changes}
              projectId={anomaly.projectId}
              series={series}
            />
          )}
          <InvestigationTimeline changes={changes} anomaly={anomaly} service={service} />
        </Stack>
        <Stack gap="3xl" minWidth={0} area="actions">
          <Assessment anomaly={anomaly} evaluation={evaluation} loading={loading} />
          <NextSteps anomaly={anomaly} />
        </Stack>
        <Container area="issues" minWidth={0}>
          {issues}
        </Container>
      </Grid>
    </Stack>
  );
}
