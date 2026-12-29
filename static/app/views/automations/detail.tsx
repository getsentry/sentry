import {Fragment, useState} from 'react';
import {IconEdit} from '@sentry/icons/edit';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {DateTime} from '@sentry/scraps/dateTime';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {getDuration} from '@sentry/scraps/duration';
import {Container, Flex} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {Placeholder} from 'sentry/components/placeholder';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TimeSince} from 'sentry/components/timeSince';
import {DetailLayout} from 'sentry/components/workflowEngine/layout/detail';
import {DetailSection} from 'sentry/components/workflowEngine/ui/detailSection';
import {t} from 'sentry/locale';
import type {Automation} from 'sentry/types/workflowEngine/automations';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {VisuallyCompleteWithData} from 'sentry/utils/performanceForSentry';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {
  makeAutomationBasePathname,
  makeAutomationEditPathname,
} from 'sentry/utils/url/automationPathnames';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useUserFromId} from 'sentry/utils/useUserFromId';
import {TopBar} from 'sentry/views/navigation/topBar';
import {NotFoundPage} from 'sentry/views/notFoundPage';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {AutomationFeedbackButton} from './components/automationFeedbackButton';
import {AutomationHistoryList} from './components/automationHistoryList';
import {AutomationStatsChart} from './components/automationStatsChart';
import {ConditionsPanel} from './components/conditionsPanel';
import {ConnectedMonitorsList} from './components/connectedMonitorsList';
import {ConnectedProjectsList} from './components/connectedProjectsList';
import {DisabledAlert} from './components/disabledAlert';
import {useAutomationEditPermission} from './hooks/useCanEditAutomation';
import {getAutomationActionsWarning} from './hooks/utils';
import {dataConditionGroupToLLMContext} from './utils/automationLLMContext';
import {useAutomationQuery, useUpdateAutomation} from './hooks';

const CONTEXT_HINT =
  'Sentry alert detail page. This alert runs its actions when an issue matches its conditions. ' +
  'triggers is the condition group that starts the alert; actionFilters are the groups that gate ' +
  'each set of actions. Every action reports where it lands — targetDisplay is the resolved ' +
  'channel, team, or user name, and targetIdentifier the raw id behind it. ' +
  'throttleMinutes is how long the alert waits before firing again for the same issue; null means ' +
  'it notifies on every trigger. statusWarning is non-null when the alert cannot run as configured. ' +
  'The page also shows a fire-history table and a stats chart. Neither is in this node, so use a ' +
  'tool call for how often this alert has actually fired.';

function AutomationDetailContentInner({automation}: {automation: Automation}) {
  const organization = useOrganization();
  const {selection} = usePageFilters();
  const {start, end, period, utc} = selection.datetime;

  const warning = getAutomationActionsWarning(automation);
  const [monitorListCursor, setMonitorListCursor] = useState<string | undefined>(
    undefined
  );
  const hasConnections = !!automation.detectorIds.length;

  useLLMContext({
    contextHint: CONTEXT_HINT,
    id: automation.id,
    name: automation.name,
    enabled: automation.enabled,
    environment: automation.environment,
    lastTriggered: automation.lastTriggered,
    // `?? null` so the key survives serialization when the alert notifies on
    // every trigger, where there is no throttle at all.
    throttleMinutes: automation.config.frequency ?? null,
    connectedMonitorIds: automation.detectorIds,
    triggers: automation.triggers
      ? dataConditionGroupToLLMContext(automation.triggers)
      : null,
    actionFilters: automation.actionFilters.map(dataConditionGroupToLLMContext),
    statusWarning: warning?.message ?? null,
  });

  return (
    <SentryDocumentTitle title={automation.name}>
      <DetailLayout>
        <TopBar.Slot
          name="breadcrumbs"
          title={{type: 'page-title', label: automation.name}}
          items={[
            {
              type: 'link',
              label: t('Alerts'),
              to: makeAutomationBasePathname(organization.slug),
            },
          ]}
        />
        <AutomationFeedbackButton />
        <DetailLayout.Body>
          <DetailLayout.Main>
            <DisabledAlert automation={automation} />

            {automation.enabled && warning && (
              <Alert variant={warning.color === 'warning' ? 'warning' : 'danger'}>
                {warning.message}
              </Alert>
            )}

            {!hasConnections && (
              <Alert variant="warning">
                {t(
                  'This alert is not connected to a project or monitor and will not trigger.'
                )}
              </Alert>
            )}

            <PageFiltersContainer>
              <Flex align="center" justify="between" gap="md">
                <DatePageFilter />
                <Flex flex={1} justify="end" gap="md">
                  <Actions automation={automation} size="sm" />
                </Flex>
              </Flex>

              <ErrorBoundary>
                <AutomationStatsChart
                  automationId={automation.id}
                  period={period ?? ''}
                  start={start ?? null}
                  end={end ?? null}
                  utc={utc ?? null}
                />
              </ErrorBoundary>

              <DetailSection title={t('History')}>
                <ErrorBoundary mini>
                  <AutomationHistoryList
                    automationId={automation.id}
                    query={{
                      ...(period && {statsPeriod: period}),
                      start: start ? getUtcDateString(start) : undefined,
                      end: end ? getUtcDateString(end) : undefined,
                      utc: utc ? 'true' : undefined,
                    }}
                  />
                </ErrorBoundary>
              </DetailSection>

              <DetailSection
                title={t('Connected Projects')}
                description={t(
                  'All issues belonging to a connected project will trigger this alert when conditions are met.'
                )}
              >
                <ErrorBoundary mini>
                  <ConnectedProjectsList automationId={automation.id} />
                </ErrorBoundary>
              </DetailSection>

              <DetailSection
                title={t('Connected Monitors')}
                description={t(
                  'Issues created by a connected monitor will trigger this alert when conditions are met.'
                )}
              >
                <ErrorBoundary mini>
                  <ConnectedMonitorsList
                    workflowId={automation.id}
                    cursor={monitorListCursor}
                    onCursor={setMonitorListCursor}
                    query="!type:issue_stream"
                  />
                </ErrorBoundary>
              </DetailSection>
            </PageFiltersContainer>
          </DetailLayout.Main>

          <DetailLayout.Sidebar>
            <DetailSection title={t('Last Triggered')}>
              {automation.lastTriggered ? (
                <Flex gap="md">
                  <TimeSince date={automation.lastTriggered} />
                  <Flex>
                    (
                    <DateTime
                      date={automation.lastTriggered}
                      year="always"
                      showTimezone
                    />
                    )
                  </Flex>
                </Flex>
              ) : (
                t('Never')
              )}
            </DetailSection>
            <DetailSection title={t('Environment')}>
              {automation.environment || t('All environments')}
            </DetailSection>
            <DetailSection title={t('Throttling')}>
              {automation.config.frequency
                ? getDuration(automation.config.frequency * 60)
                : t('Notify on every trigger')}
            </DetailSection>
            <DetailSection title={t('Conditions')}>
              <ErrorBoundary mini>
                <ConditionsPanel
                  triggers={automation.triggers}
                  actionFilters={automation.actionFilters}
                />
              </ErrorBoundary>
            </DetailSection>
            <DetailSection title={t('Details')}>
              <ErrorBoundary mini>
                <Container marginBottom="xl">
                  <DescriptionList striped>
                    <DescriptionList.Term>{t('Date created')}</DescriptionList.Term>
                    <DescriptionList.Details>
                      <DateTime date={automation.dateCreated} mode="date" year="always" />
                    </DescriptionList.Details>
                    <DescriptionList.Term>{t('Created by')}</DescriptionList.Term>
                    <DescriptionList.Details>
                      <UserDisplayName id={automation.createdBy} />
                    </DescriptionList.Details>
                    <DescriptionList.Term>{t('Last modified')}</DescriptionList.Term>
                    <DescriptionList.Details>
                      <TimeSince date={automation.dateUpdated} />
                    </DescriptionList.Details>
                  </DescriptionList>
                </Container>
              </ErrorBoundary>
            </DetailSection>
          </DetailLayout.Sidebar>
        </DetailLayout.Body>
      </DetailLayout>
    </SentryDocumentTitle>
  );
}

const AutomationDetailContent = registerLLMContext(
  'alert-detail',
  AutomationDetailContentInner
);

function AutomationDetailLoadingStates({automationId}: {automationId: string}) {
  const organization = useOrganization();
  const {
    data: automation,
    isPending,
    isError,
    error,
    refetch,
  } = useAutomationQuery(automationId);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isNotFoundError(error)) {
    return (
      <NotFoundPage
        title={t('Unknown Alert')}
        parent={t('Alerts')}
        returnTo={{
          label: t('Go to alerts'),
          to: makeAutomationBasePathname(organization.slug),
        }}
      />
    );
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  return <AutomationDetailContent automation={automation} />;
}

export default function AutomationDetail() {
  const params = useParams<{automationId: string}>();

  const {data: automation, isPending} = useAutomationQuery(params.automationId);

  return (
    <VisuallyCompleteWithData
      id="AutomationDetails-Body"
      isLoading={isPending}
      hasData={defined(automation)}
    >
      <AutomationDetailLoadingStates automationId={params.automationId} />
    </VisuallyCompleteWithData>
  );
}

function Actions({automation, size}: {automation: Automation; size?: 'sm'}) {
  const organization = useOrganization();
  const {mutate: updateAutomation, isPending: isUpdating} = useUpdateAutomation();
  const {
    canEdit,
    disabledReason,
    isPending: isPermissionPending,
  } = useAutomationEditPermission(automation.id);
  const permissionTooltip = {'aria-label': t('Alert permissions'), title: disabledReason};

  const toggleDisabled = () => {
    const newEnabled = !automation.enabled;
    updateAutomation(
      {id: automation.id, name: automation.name, enabled: newEnabled},
      {
        onSuccess: () => {
          toast.success(newEnabled ? t('Alert enabled') : t('Alert disabled'));
        },
      }
    );
  };

  return (
    <Fragment>
      <Button
        variant="secondary"
        size={size}
        onClick={toggleDisabled}
        busy={isUpdating || isPermissionPending}
        disabled={!canEdit}
        tooltipProps={permissionTooltip}
      >
        {automation.enabled ? t('Disable') : t('Enable')}
      </Button>
      <LinkButton
        to={makeAutomationEditPathname(organization.slug, automation.id)}
        disabled={!canEdit}
        tooltipProps={permissionTooltip}
        variant="primary"
        icon={<IconEdit />}
        size={size}
      >
        {t('Edit')}
      </LinkButton>
    </Fragment>
  );
}

function UserDisplayName({id}: {id: string | undefined}) {
  const {data: createdByUser, isPending} = useUserFromId({
    id: id ? Number(id) : undefined,
  });
  if (!id) {
    return '—';
  }
  if (isPending) {
    return <Placeholder height="20px" />;
  }
  return createdByUser?.name || createdByUser?.email || t('Unknown');
}
