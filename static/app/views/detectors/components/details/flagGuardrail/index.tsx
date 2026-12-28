import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {useFlagGuardrails} from 'sentry/components/featureFlags/flagGuardrails';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {DetailLayout} from 'sentry/components/workflowEngine/layout/detail';
import {DetailSection} from 'sentry/components/workflowEngine/ui/detailSection';
import {t} from 'sentry/locale';
import type {FlagGuardrailDetector} from 'sentry/types/workflowEngine/detectors';
import {
  DisableDetectorAction,
  EditDetectorAction,
} from 'sentry/views/detectors/components/details/common/actions';
import {DetectorDetailsAssignee} from 'sentry/views/detectors/components/details/common/assignee';
import {DetectorDetailsAutomations} from 'sentry/views/detectors/components/details/common/automations';
import {DetectorDetailsDescription} from 'sentry/views/detectors/components/details/common/description';
import {DisabledAlert} from 'sentry/views/detectors/components/details/common/disabledAlert';
import {DetectorExtraDetails} from 'sentry/views/detectors/components/details/common/extraDetails';
import {DetectorDetailsHeader} from 'sentry/views/detectors/components/details/common/header';
import {DetectorDetailsOpenPeriodIssues} from 'sentry/views/detectors/components/details/common/openPeriodIssues';
import {describeFlagGuardrailDetector} from 'sentry/views/detectors/components/forms/flagGuardrail/flagGuardrailFormData';
import {useCanEditDetector} from 'sentry/views/detectors/utils/useCanEditDetector';
import {
  GuardrailComparisonTable,
  RollbackControl,
} from 'sentry/views/explore/sessions/flagGuardrails';

import {RollbackTargetForm} from './rollbackTargetForm';

/**
 * The guardrail's flag-on against flag-off comparison now, its rollback target and
 * the Roll back button: what the flag's drawer shows, for this one guardrail.
 */
function GuardrailNow({detector}: {detector: FlagGuardrailDetector}) {
  const {data, isPending, isError} = useFlagGuardrails(detector.config.flag);
  const guardrail = data?.find(row => row.monitor.id === detector.id);
  const canEdit = useCanEditDetector({
    detectorType: detector.type,
    projectId: detector.projectId,
  });

  if (isPending) {
    return <LoadingIndicator mini />;
  }
  if (isError || !guardrail) {
    return (
      <Text variant="muted">{t('Could not load this guardrail’s comparison.')}</Text>
    );
  }
  return (
    <Stack gap="2xl">
      <DetailSection
        title={t('Flag On Against Off')}
        description={
          guardrail.rateName
            ? t(
                '%s with the flag on against off, in the same release and cohort.',
                guardrail.rateName
              )
            : undefined
        }
      >
        {guardrail.error ? (
          <Text variant="danger">{guardrail.error}</Text>
        ) : (
          <GuardrailComparisonTable guardrail={guardrail} />
        )}
      </DetailSection>
      <DetailSection title={t('Rollback')}>
        <RollbackControl guardrail={guardrail} />
        {canEdit ? (
          <RollbackTargetForm
            // Remount on a saved change, so the form starts from what is stored.
            key={`${guardrail.rollback?.provider}-${guardrail.rollback?.automatic}-${guardrail.rollback?.hasToken}`}
            detectorId={detector.id}
            flag={guardrail.flag}
            rollback={guardrail.rollback}
          />
        ) : null}
      </DetailSection>
    </Stack>
  );
}

export function FlagGuardrailDetectorDetails({
  detector,
}: {
  detector: FlagGuardrailDetector;
}) {
  return (
    <DetailLayout>
      <DetectorDetailsHeader detector={detector} />
      <DetailLayout.Body>
        <DetailLayout.Main>
          <DisabledAlert
            detector={detector}
            message={t('This guardrail is disabled and not creating issues.')}
          />
          <Flex align="center" justify="between" gap="md">
            <DatePageFilter />
            <Flex flex={1} justify="end" gap="md">
              <DisableDetectorAction detector={detector} />
              <EditDetectorAction detector={detector} />
            </Flex>
          </Flex>
          <ErrorBoundary mini>
            <GuardrailNow detector={detector} />
          </ErrorBoundary>
          <ErrorBoundary mini>
            <DetectorDetailsOpenPeriodIssues detector={detector} />
          </ErrorBoundary>
          <DetectorDetailsAutomations detector={detector} />
        </DetailLayout.Main>
        <DetailLayout.Sidebar>
          <DetailSection title={t('Detect')}>
            <Text>{describeFlagGuardrailDetector(detector)}</Text>
            {detector.config.query ? (
              <Text size="sm" variant="muted" monospace>
                {detector.config.query}
              </Text>
            ) : null}
          </DetailSection>
          <DetectorDetailsAssignee owner={detector.owner} />
          <DetectorDetailsDescription description={detector.description} />
          <DetectorExtraDetails>
            <DetectorExtraDetails.DateCreated detector={detector} />
            <DetectorExtraDetails.CreatedBy detector={detector} />
            <DetectorExtraDetails.LastModified detector={detector} />
            <DetectorExtraDetails.Environment detector={detector} />
          </DetectorExtraDetails>
        </DetailLayout.Sidebar>
      </DetailLayout.Body>
    </DetailLayout>
  );
}
