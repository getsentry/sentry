import type {ReactNode} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconClose} from '@sentry/icons/close';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button, LinkButton} from '@sentry/scraps/button';
import {Disclosure} from '@sentry/scraps/disclosure';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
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
  const evaluatorSummary =
    anomaly.reason === 'low_evidence'
      ? t('Too few independent signals backed this change.')
      : anomaly.reason === 'routine'
        ? t('Similar changes are routine for this series.')
        : checks.length > 0
          ? t(
              'Sustained for %s of %s minutes and backed by more than one signal.',
              flagged,
              checks.length
            )
          : t('Backed by more than one independent signal.');
  const summary = review
    ? review === 'real'
      ? t('You marked this as a real anomaly.')
      : t('You marked this as noise.')
    : evaluatorSummary;
  const ruledOut = anomaly.status === 'ruled_out';
  const range =
    latest?.lower !== null &&
    latest?.lower !== undefined &&
    latest.upper !== null &&
    latest.upper !== undefined
      ? t(
          'Normal range %s – %s',
          formatValue(evidence.metric, latest.lower),
          formatValue(evidence.metric, latest.upper)
        )
      : null;
  const required = evaluation?.quorumRequired;
  const routine = ruledOut && anomaly.reason === 'routine';
  const lowEvidence = ruledOut && anomaly.reason === 'low_evidence';
  const criteria: Array<{
    detail: string;
    passed: boolean;
    title: string;
    visual?: ReactNode;
  }> = [
    {
      title: t('%s vs baseline', changeLabel(evidence)),
      detail: routine
        ? t('Routine for this series')
        : (range ?? comparison(evidence) ?? ''),
      visual:
        evidence.actual !== null && evidence.expected !== null ? (
          <Stack gap="xs" paddingTop="xs">
            {(
              [
                [t('Expected'), evidence.expected, 'tertiary'],
                [t('Observed'), evidence.actual, 'accent.vibrant'],
              ] as const
            ).map(([label, value, color]) => (
              <Flex key={label} align="center" gap="md">
                <Container width="64px" flexShrink={0}>
                  <Text size="xs" variant="muted">
                    {label}
                  </Text>
                </Container>
                <Container flex={1} minWidth={0}>
                  <Container
                    height="8px"
                    borderColor={color === 'tertiary' ? 'neutral.moderate' : undefined}
                    radius="full"
                    background={color}
                    width={`${Math.max(2, (value / Math.max(evidence.actual ?? 0, evidence.expected ?? 0, 1e-9)) * 100)}%`}
                  />
                </Container>
                <Text size="xs" tabular>
                  {formatValue(evidence.metric, value)}
                </Text>
              </Flex>
            ))}
          </Stack>
        ) : null,
      passed: !routine,
    },
    ...(required && checks.length > 0 && !routine
      ? [
          {
            title: t('Sustained'),
            detail: t(
              '%s of %s minutes flagged, %s needed',
              flagged,
              checks.length,
              required
            ),
            passed: flagged >= required,
          },
        ]
      : []),
    ...(routine
      ? []
      : [
          {
            title: t('Independent signals'),
            detail: lowEvidence
              ? t('Too few independent signals back it')
              : t('Backed by more than one signal'),
            passed: !lowEvidence,
          },
        ]),
  ];
  return (
    <Stack gap="lg">
      <Heading as="h2" size="xl">
        {t('Is this a real anomaly?')}
      </Heading>
      <Stack borderColor="primary" radius="lg" padding="lg" gap="md">
        <Flex justify="between" align="start" gap="lg">
          <Stack gap="md" minWidth={0}>
            {loading ? (
              <Placeholder width="160px" height="16px" />
            ) : (
              <Stack gap="xs" align="start">
                <Tag variant={isReal ? 'info' : 'muted'}>
                  {isReal ? t('Real') : t('Noise')}
                </Tag>
                <Text size="sm" variant="muted">
                  {summary}
                </Text>
              </Stack>
            )}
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
            <Stack gap="lg">
              {criteria.map(item => (
                <Flex key={item.title} gap="md" align="start">
                  <Container paddingTop="2xs">
                    {item.passed ? (
                      <IconCheckmark size="sm" variant="success" />
                    ) : (
                      <IconClose size="sm" variant="muted" />
                    )}
                  </Container>
                  <Stack minWidth={0}>
                    <Text size="sm" bold>
                      {item.title}
                    </Text>
                    <Text size="sm" variant="muted" wordBreak="break-word">
                      {item.detail}
                    </Text>
                    {item.visual}
                  </Stack>
                </Flex>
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
