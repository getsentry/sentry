import {useId} from 'react';

import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {PlaceholderBar} from 'sentry/views/investigations/hypotheses/hypothesisPlaceholder';
import type {
  InvestigationActionRequest,
  InvestigationDetail,
} from 'sentry/views/investigations/types';

import {ActionRequestCard, isStaleActionRequest} from './actionRequestCard';

type NextStepCardProps = {
  actionRequests: InvestigationActionRequest[] | undefined;
  investigationId: string;
  source?: InvestigationDetail['source'];
  waitingOnRun?: boolean;
  workflowNextStepStatus?: string | null;
};

export function NextStepCard({
  actionRequests,
  investigationId,
  source,
  waitingOnRun = false,
  workflowNextStepStatus,
}: NextStepCardProps) {
  const heading = t('Recommended action');

  const actionRequest = getPrimaryActionRequest(actionRequests ?? []);

  if (actionRequest) {
    return (
      <ActionRequestCard
        actionRequest={actionRequest}
        finishing={workflowNextStepStatus === 'running'}
        heading={heading}
        investigationId={investigationId}
        runProcessing={waitingOnRun}
        source={source}
      />
    );
  }

  if (['ready', 'pending', 'running'].includes(workflowNextStepStatus ?? '')) {
    return <NextStepPlaceholder heading={heading} />;
  }

  if (workflowNextStepStatus === 'failed') {
    return <NextStepFailed heading={heading} />;
  }

  return null;
}

function getPrimaryActionRequest(actionRequests: InvestigationActionRequest[]) {
  const revision = Math.max(
    ...actionRequests.map(actionRequest => actionRequest.reportRevision)
  );
  return actionRequests
    .filter(
      actionRequest =>
        actionRequest.primary &&
        actionRequest.reportRevision >= revision &&
        (actionRequest.state !== 'superseded' || isStaleActionRequest(actionRequest))
    )
    .toSorted(
      (a, b) =>
        Number(a.state === 'withdrawn') - Number(b.state === 'withdrawn') ||
        Number(b.id) - Number(a.id)
    )[0];
}

function NextStepFailed({heading}: {heading: string}) {
  const headingId = useId();
  return (
    <Stack as="section" gap="md" aria-labelledby={headingId}>
      <Heading as="h2" size="lg" id={headingId}>
        {heading}
      </Heading>
      <Text as="p" size="md" density="comfortable" variant="muted">
        {t('Seer could not suggest a next step for this investigation.')}
      </Text>
    </Stack>
  );
}

function NextStepPlaceholder({heading}: {heading: string}) {
  const headingId = useId();
  return (
    <Stack as="section" gap="lg" aria-labelledby={headingId} aria-busy>
      <Heading as="h2" size="lg" id={headingId}>
        {heading}
      </Heading>
      <Stack gap="sm" aria-hidden>
        <PlaceholderBar height="12px" />
        <PlaceholderBar height="12px" width="65%" />
      </Stack>
    </Stack>
  );
}
