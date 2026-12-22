import {Fragment} from 'react';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Disclosure} from '@sentry/scraps/disclosure';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {NextStepCard} from 'sentry/views/investigations/actionRequests/nextStepCard';
import {useInvestigationDetail} from 'sentry/views/investigations/detail/useInvestigationDetail';
import {InvestigationSummaryCard} from 'sentry/views/investigations/investigationSummaryCard';
import {getInvestigationPath} from 'sentry/views/investigations/utils';

import {changeLabel, comparison, formatValue, seriesName} from './format';
import {getAnomalyPath} from './paths';
import type {Anomaly, Evaluation} from './types';

export function Assessment({
  anomaly,
  evaluation,
  loading,
}: {
  anomaly: Anomaly;
  loading: boolean;
  evaluation?: Evaluation;
}) {
  const organization = useOrganization();
  const user = useUser();
  const [review, setReview] = useLocalStorageState<'real' | 'noise' | null>(
    `anomaly-review:${organization.id}:${user.id}:${anomaly.investigationId ?? anomaly.eventId}`,
    null
  );
  // Publication can lag the root episode, or represent a later reopening of its group.
  const {evidence} = anomaly;
  const opening = evaluation?.opens.find(
    open =>
      open.series.environment === anomaly.environment &&
      open.series.signal === evidence.signal &&
      open.series.metric === evidence.metric &&
      open.series.dimensionValue === (evidence.dimensionValue ?? '') &&
      open.changeType === evidence.changeType &&
      Date.parse(open.startedAt) === Date.parse(evidence.startedAt ?? '')
  );
  const index =
    opening && evaluation
      ? evaluation.minutes.findIndex(point => point.timestamp === opening.timestamp)
      : -1;
  const checks =
    evaluation?.quorumWindow && index >= 0
      ? evaluation.minutes.slice(
          Math.max(0, index + 1 - evaluation.quorumWindow),
          index + 1
        )
      : [];
  const flagged = checks.filter(point => point.flagged).length;
  const isReal = review ? review === 'real' : anomaly.status !== 'ruled_out';
  const latest = checks.at(-1);
  const parameters: Array<[string, string]> = [
    [
      t('Evidence required'),
      evaluation?.quorumRequired && evaluation.quorumWindow
        ? t(
            '%s flagged minutes in a %s-minute window',
            evaluation.quorumRequired,
            evaluation.quorumWindow
          )
        : t('Not applicable for this change type'),
    ],
    [
      t('Evidence found'),
      checks.length ? t('%s of %s minutes flagged', flagged, checks.length) : t('None'),
    ],
    [t('Observed vs expected'), comparison(evidence) ?? t('Unavailable')],
    [
      t('Expected range'),
      latest?.lower !== null &&
      latest?.lower !== undefined &&
      latest.upper !== null &&
      latest.upper !== undefined
        ? `${formatValue(evidence.metric, latest.lower)} – ${formatValue(evidence.metric, latest.upper)}`
        : t('Unavailable'),
    ],
    [t('Change type'), evidence.changeType?.replaceAll('_', ' ') ?? t('Unknown')],
    [
      t('Confidence'),
      evidence.confidence === null
        ? t('Unavailable')
        : `${Math.round(evidence.confidence * 100)}%`,
    ],
    [
      t('Independent signals'),
      t('Low-urgency anomalies need at least 2 backing signals to be reported'),
    ],
    [
      t('Evaluator outcome'),
      anomaly.status === 'ruled_out'
        ? anomaly.reason === 'low_evidence'
          ? t('Ruled out: too few independent signals')
          : t('Ruled out: routine for this series')
        : t('Reported as a real anomaly'),
    ],
  ];
  const byLabel = new Map(parameters);
  const pick = (labels: string[]): Array<[string, string]> =>
    labels.flatMap(label => {
      const value = byLabel.get(label);
      return value && value !== t('Unavailable')
        ? [[label, value] as [string, string]]
        : [];
    });
  const groups = [
    {
      title: t('Detector'),
      rows: pick([
        t('Change type'),
        t('Observed vs expected'),
        t('Expected range'),
        t('Confidence'),
      ]),
    },
    {
      title: t('Evaluator'),
      rows: pick([
        t('Evidence required'),
        t('Evidence found'),
        t('Independent signals'),
        t('Evaluator outcome'),
      ]),
    },
  ].filter(group => group.rows.length);
  return (
    <Stack gap="lg">
      <Heading as="h2" size="xl">
        {t('Is this a real anomaly?')}
      </Heading>
      <Stack borderColor="primary" radius="lg" padding="lg" gap="md">
        <Flex justify="between" align="start" gap="lg">
          <Stack gap="md" minWidth={0}>
            <Flex align="center" gap="sm" wrap="wrap">
              {loading ? (
                <Placeholder width="160px" height="16px" />
              ) : (
                <Text size="sm">
                  {checks.length
                    ? t('%s of %s minutes flagged in the replay', flagged, checks.length)
                    : evidence.changeType === 'change_point'
                      ? t('This replay does not evaluate sustained shifts.')
                      : evaluation
                        ? t('No matching episode opening in this replay window.')
                        : t('No replay checks available.')}
                </Text>
              )}
              {review && (
                <Tag variant={review === 'real' ? 'info' : 'muted'}>
                  {review === 'real' ? t('Real') : t('Noise')}
                </Tag>
              )}
            </Flex>
            {checks.length > 0 && (
              <Flex gap="xs" align="center">
                {checks.map(point => (
                  <Container
                    key={point.timestamp}
                    width="18px"
                    height="6px"
                    radius="full"
                    background={point.flagged ? 'accent.vibrant' : 'tertiary'}
                    borderColor={point.flagged ? undefined : 'neutral.moderate'}
                  />
                ))}
                <InfoTip
                  title={t(
                    'The replay needed %s flagged minutes in a %s-minute window to open this episode. This is not a verification verdict.',
                    evaluation?.quorumRequired,
                    evaluation?.quorumWindow
                  )}
                />
              </Flex>
            )}
          </Stack>
          <Button size="sm" onClick={() => setReview(isReal ? 'noise' : 'real')}>
            {isReal ? t('Mark as noise') : t('Mark as real')}
          </Button>
        </Flex>
        <Disclosure>
          <Disclosure.Title>{t('How this was determined')}</Disclosure.Title>
          <Disclosure.Content>
            <Stack gap="xl">
              {groups.map(group => (
                <Stack key={group.title} gap="sm">
                  <Text size="xs" bold variant="muted" uppercase>
                    {group.title}
                  </Text>
                  <Grid columns="max-content minmax(0, 1fr)" columnGap="2xl" rowGap="sm">
                    {group.rows.map(([label, value]) => (
                      <Fragment key={label}>
                        <Text size="sm" variant="muted">
                          {label}
                        </Text>
                        <Text size="sm" wordBreak="break-word">
                          {value}
                        </Text>
                      </Fragment>
                    ))}
                  </Grid>
                </Stack>
              ))}
            </Stack>
          </Disclosure.Content>
        </Disclosure>
      </Stack>
    </Stack>
  );
}

export function NextSteps({anomaly}: {anomaly: Anomaly}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {investigationId, eventId} = anomaly;
  const path = investigationId
    ? getInvestigationPath(organization.slug, investigationId)
    : null;
  const launch = useMutation({
    mutationFn: () =>
      fetchMutation({
        method: 'POST',
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/anomaly-detection/events/$eventId/investigate/',
          {path: {organizationIdOrSlug: organization.slug, eventId: eventId ?? ''}}
        ),
      }),
    onSuccess: () => queryClient.invalidateQueries(),
    onError: () => toast.error(t('Could not launch the investigation.')),
  });
  function sendToClaude() {
    const {evidence} = anomaly;
    const prompt = [
      `Investigate this Sentry anomaly with the Sentry MCP: ${new URL(getAnomalyPath(organization.slug, anomaly), window.location.origin)}`,
      `Project ID: ${anomaly.projectId}, environment: ${anomaly.environment || '(none)'}`,
      `Detected: ${anomaly.detectedAt ?? 'unknown'}`,
      `Observed signal: ${seriesName(evidence)} · ${changeLabel(evidence)} ${comparison(evidence) ?? ''}`,
    ].join('\n');
    testableWindowLocation.assign(
      `claude://code/new?q=${encodeURIComponent(prompt.toWellFormed())}`
    );
  }
  return (
    <Stack gap="lg">
      <Heading as="h2" size="xl">
        {t('Investigation')}
      </Heading>
      {investigationId ? (
        <InvestigationPreview investigationId={investigationId} />
      ) : null}
      <Flex gap="md" wrap="wrap">
        {path ? (
          <LinkButton size="sm" variant="primary" to={path}>
            {t('View investigation')}
          </LinkButton>
        ) : (
          <Button
            size="sm"
            variant="primary"
            disabled={!eventId || launch.isPending || launch.isSuccess}
            busy={launch.isPending}
            onClick={() => launch.mutate()}
          >
            {launch.isSuccess ? t('Investigation requested') : t('Launch investigation')}
          </Button>
        )}
        <Button
          size="sm"
          onClick={sendToClaude}
          tooltipProps={{
            title: t('Open a new Claude Code session with the anomaly details.'),
          }}
        >
          {t('Send to Claude')}
        </Button>
      </Flex>
      {launch.isSuccess && (
        <Text size="sm" variant="muted">
          {t('Seer is starting the investigation. This page links to it once it exists.')}
        </Text>
      )}
    </Stack>
  );
}

function InvestigationPreview({investigationId}: {investigationId: string}) {
  const {data: investigation} = useInvestigationDetail(investigationId);
  if (!investigation) {
    return <Placeholder height="80px" />;
  }
  return (
    <Stack gap="xl">
      <InvestigationSummaryCard
        summary={investigation.summary}
        summaryDescription={investigation.summaryDescription}
      />
      <NextStepCard
        actionRequests={investigation.actionRequests}
        investigationId={investigation.id}
        source={investigation.source}
        workflowNextStepStatus={investigation.workflowReport?.nextStepStatus}
      />
    </Stack>
  );
}
