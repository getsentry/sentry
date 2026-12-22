import {IconChevron} from '@sentry/icons/chevron';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button, ButtonBar, LinkButton} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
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

import {changeLabel, comparison, seriesName} from './format';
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
  const primary = review === 'noise' ? 'real' : 'noise';
  return (
    <Stack gap="lg">
      <Heading as="h2" size="xl">
        {t('Is this a real anomaly?')}
      </Heading>
      <Stack borderColor="primary" radius="lg" padding="lg" gap="md">
        <Flex justify="between" align="center" wrap="wrap" gap="sm">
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
        <Flex>
          <ButtonBar>
            <Button size="sm" onClick={() => setReview(primary)}>
              {primary === 'noise' ? t('Mark noise') : t('Mark real')}
            </Button>
            <DropdownMenu
              size="sm"
              trigger={(props, isOpen) => (
                <OverlayTrigger.IconButton
                  {...props}
                  size="sm"
                  icon={<IconChevron size="xs" direction={isOpen ? 'up' : 'down'} />}
                  aria-label={t('More assessment options')}
                />
              )}
              items={
                review
                  ? [
                      {
                        key: 'clear',
                        label: t('Clear assessment'),
                        onAction: () => setReview(null),
                      },
                    ]
                  : [
                      {
                        key: 'real',
                        label: t('Mark real'),
                        onAction: () => setReview('real'),
                      },
                    ]
              }
            />
          </ButtonBar>
        </Flex>
        <Text size="xs" variant="muted">
          {t('Only you can see this assessment in this browser. It won’t change alerts.')}
        </Text>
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
