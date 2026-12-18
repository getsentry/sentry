import {Fragment, type ReactNode} from 'react';
import {useParams} from 'react-router';
import {IconIssues} from '@sentry/icons/issues';
import {IconSeer} from '@sentry/icons/seer';
import {useQuery} from '@tanstack/react-query';
import {parseAsString, parseAsStringLiteral, useQueryState, useQueryStates} from 'nuqs';

import {FeatureBadge} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Tabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {AnsiText} from 'sentry/components/ansiText';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {AssessImpactButton} from 'sentry/components/issues/impact/assessImpact';
import {ImpactBadge} from 'sentry/components/issues/impact/impactBadge';
import {
  useAssessedImpact,
  useHasImpactAssessment,
} from 'sentry/components/issues/impact/utils';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getMessage, getTitle} from 'sentry/utils/events';
import {formatPercentage} from 'sentry/utils/number/formatPercentage';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {
  buildDetectorZoomQuery,
  type ZoomRangeMs,
} from 'sentry/views/detectors/components/details/common/buildDetectorZoomQuery';
import {getInvestigationPath} from 'sentry/views/investigations/utils';
import {GroupActions} from 'sentry/views/issueDetails/actions/index';
import {ActivitySection} from 'sentry/views/issueDetails/activitySection';
import {
  IssueDetailsContextProvider,
  useIssueDetails,
} from 'sentry/views/issueDetails/context';
import {EventDetailsHeader} from 'sentry/views/issueDetails/eventDetailsHeader';
import {GroupDataContextProvider} from 'sentry/views/issueDetails/groupDataContext';
import {GroupEventDetails} from 'sentry/views/issueDetails/groupEventDetails/groupEventDetails';
import {GroupPriority} from 'sentry/views/issueDetails/groupPriority';
import {
  relatedIssuesApiOptions,
  type RelatedIssue,
} from 'sentry/views/issueDetails/groupRelatedIssues/relatedIssuesApiOptions';
import {GroupHeaderAssigneeSelector} from 'sentry/views/issueDetails/header/assigneeSelector';
import {GroupEntityHeader} from 'sentry/views/issueDetails/header/groupEntityHeader';
import {issueFirstLastReleaseQueryOptions} from 'sentry/views/issueDetails/issueFirstLastReleaseQueryOptions';
import {
  ExternalIssueListContent,
  ExternalIssueListLinkButton,
  useExternalIssueList,
} from 'sentry/views/issueDetails/sidebar/externalIssueList';
import {
  IssuePeopleHovercard,
  useIssuePeople,
} from 'sentry/views/issueDetails/sidebar/issuePeopleHovercard';
import {groupApiOptions} from 'sentry/views/issueDetails/useGroup';
import {useGroupEvent} from 'sentry/views/issueDetails/useGroupEvent';
import {useIssueDrawersFromUrl} from 'sentry/views/issueDetails/useIssueDrawersFromUrl';
import {useSyncDetectorDetails} from 'sentry/views/issueDetails/useSyncDetectorDetails';

import {InboxIssueKeyTelemetry} from './inboxIssueKeyTelemetry';
import {InboxIssueSeen} from './inboxIssueSeen';
import {InboxIssueStackTrace} from './inboxIssueStackTrace';

const inboxIssueTabParser = parseAsStringLiteral(['overview', 'telemetry'] as const)
  .withDefault('overview')
  .withOptions({history: 'push'});

const timeRangeParsers = {
  start: parseAsString,
  end: parseAsString,
  statsPeriod: parseAsString,
};

interface InboxIssuePreviewProps {
  groupId: string;
}

export default function InboxIssuePreviewRoute() {
  const {id} = useParams<'id'>();
  return id ? <InboxIssuePreview groupId={id} /> : null;
}

export function InboxIssuePreview({groupId}: InboxIssuePreviewProps) {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {
    data: group,
    isPending: isGroupPending,
    isError,
    refetch,
  } = useQuery({
    ...groupApiOptions({
      organizationSlug: organization.slug,
      groupId,
      environments: [],
      expandDerivedData: true,
    }),
    retry: false,
  });
  const {data: event, isPending: isEventPending} = useGroupEvent({
    groupId,
    eventId: undefined,
  });

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  if (isGroupPending || isEventPending) {
    return <LoadingIndicator />;
  }

  const project = projects.find(p => p.id === group.project.id) ?? group.project;

  // Keyed so drawers opened for one issue close when previewing another.
  return (
    <InboxIssuePreviewContent
      key={group.id}
      group={group}
      project={project}
      event={event}
    />
  );
}

interface InboxIssueSectionProps {
  event: Event | undefined;
  group: Group;
  project: Project;
}

function InboxIssuePreviewContent({group, project, event}: InboxIssueSectionProps) {
  const [tab, setTab] = useQueryState('preview', inboxIssueTabParser);
  const [, setTimeRange] = useQueryStates(timeRangeParsers);
  useIssueDrawersFromUrl({group, project});

  function showTelemetry(zoomRange: ZoomRangeMs) {
    const {start, end, statsPeriod} = buildDetectorZoomQuery({}, zoomRange);
    // nuqs batches both updates into one history entry, so Back returns to the Overview
    setTimeRange({
      start: start ?? null,
      end: end ?? null,
      statsPeriod: statsPeriod ?? null,
    });
    setTab('telemetry');
  }

  return (
    <GroupDataContextProvider group={group} project={project}>
      <Stack flex={1} containerType="inline-size">
        <InboxIssuePreviewHeader group={group} project={project} event={event} />
        <Tabs
          aria-label={t('Issue preview')}
          value={tab}
          onChange={key => void setTab(key)}
        >
          {({TabList, TabPanels}) => (
            <Fragment>
              <Container background="primary" borderBottomColor="primary">
                <TabList>
                  <TabList.Item key="overview">{t('Overview')}</TabList.Item>
                  <TabList.Item key="telemetry">{t('Telemetry')}</TabList.Item>
                </TabList>
              </Container>
              <Stack flex="1" height="auto" paddingTop="0">
                {layoutProps => (
                  <TabPanels {...layoutProps}>
                    <TabPanels.Item key="overview">
                      <IssueDetailsContextProvider scrollContext="pane">
                        <InboxIssueOverview
                          group={group}
                          project={project}
                          event={event}
                          onZoom={showTelemetry}
                        />
                      </IssueDetailsContextProvider>
                    </TabPanels.Item>
                    <TabPanels.Item key="telemetry">
                      <PageFiltersContainer
                        key={project.id}
                        skipLoadLastUsed
                        skipInitializeUrlParams
                        disablePersistence
                        forceProject={project}
                        shouldForceProject
                      >
                        <InboxIssueTelemetry
                          group={group}
                          project={project}
                          event={event}
                        />
                      </PageFiltersContainer>
                    </TabPanels.Item>
                  </TabPanels>
                )}
              </Stack>
            </Fragment>
          )}
        </Tabs>
      </Stack>
    </GroupDataContextProvider>
  );
}

function InboxIssuePreviewHeader({group, project, event}: InboxIssueSectionProps) {
  const impact = useAssessedImpact(group);
  const people = useIssuePeople(group);

  return (
    <Fragment>
      <GroupEntityHeader group={group} project={project} linkTitle />
      <Flex
        justify="between"
        align="center"
        gap="md"
        wrap="wrap"
        padding="lg xl md"
        background="primary"
      >
        <GroupActions group={group} project={project} event={event ?? null} />
        <Flex align="center" gap="md">
          {impact && <ImpactBadge impact={impact} group={group} hovercard />}
          {people && <IssuePeopleHovercard {...people} />}
        </Flex>
      </Flex>
    </Fragment>
  );
}

function InboxIssueOverview({
  group,
  project,
  event,
  onZoom,
}: InboxIssueSectionProps & {onZoom: (zoomRange: ZoomRangeMs) => void}) {
  const location = useLocation();
  const highlightedActivityId = location.hash.match(/^#activity[-=](.+)$/)?.[1];
  useSyncDetectorDetails({event, project});

  return (
    <Grid
      flex={1}
      columns={{zero: 'minmax(0, 1fr)', xl: 'minmax(0, 1fr) 300px'}}
      background="primary"
    >
      <Stack gap="xl" padding="lg xl" minWidth={0}>
        <ErrorBoundary mini>
          <InboxIssueKeyTelemetry group={group} event={event} onZoom={onZoom} />
        </ErrorBoundary>
        {event && <InboxIssueStackTrace event={event} group={group} />}
        <Stack gap="lg">
          <Heading as="h3" size="md">
            {t('Issue timeline')}
          </Heading>
          <ActivitySection
            group={group}
            highlightedActivityId={highlightedActivityId}
            minHeight={40}
            variant="standalone"
            placeholder={t('Add a comment. Tag users with @, or teams with #')}
          />
        </Stack>
      </Stack>
      <Container
        as="aside"
        aria-label={t('Issue overview')}
        background="primary"
        padding="lg xl"
        borderLeftColor={{zero: 'none', xl: 'primary'}}
        borderTopColor={{zero: 'primary', xl: 'none'}}
        minWidth={0}
      >
        <InboxIssueSidebar group={group} project={project} event={event} />
      </Container>
    </Grid>
  );
}

function InboxIssueSidebar({group, project, event}: InboxIssueSectionProps) {
  const {detectorDetails} = useIssueDetails();
  const {detectorType, detectorId, detectorPath, description} = detectorDetails;

  return (
    <Stack gap="xl">
      <SidebarField label={t('Assignee')}>
        <Flex>
          <GroupHeaderAssigneeSelector
            group={group}
            project={project}
            event={event ?? null}
          />
        </Flex>
      </SidebarField>
      <ErrorBoundary mini>
        <InboxImpactField group={group} />
      </ErrorBoundary>
      <SidebarField label={t('Priority')}>
        <GroupPriority group={group} />
      </SidebarField>
      <ErrorBoundary mini>
        <InboxIssueSeenFields group={group} />
      </ErrorBoundary>
      <ErrorBoundary mini>
        <SidebarField label={t('Related')}>
          <InboxIssueRelated group={group} />
        </SidebarField>
      </ErrorBoundary>
      <ErrorBoundary mini>
        <InboxIssueExternalLinks group={group} event={event} />
      </ErrorBoundary>
      {detectorType === 'metric_alert' && detectorId && detectorPath && (
        <SidebarField label={t('Metric monitor')}>
          <Stack gap="md">
            <Text variant="muted">{description}</Text>
            <LinkButton size="sm" to={detectorPath}>
              {t('View monitor details')}
            </LinkButton>
          </Stack>
        </SidebarField>
      )}
    </Stack>
  );
}

function InboxImpactField({group}: {group: Group}) {
  const impact = useAssessedImpact(group);
  const canAssessImpact = useHasImpactAssessment();

  if (!impact && !canAssessImpact) {
    return null;
  }

  return (
    <SidebarField label={t('Impact')} leadingItems={<FeatureBadge type="alpha" />}>
      {impact ? (
        <Flex>
          <ImpactBadge impact={impact} group={group} hovercard />
        </Flex>
      ) : (
        <AssessImpactButton group={group} />
      )}
    </SidebarField>
  );
}

function InboxIssueSeenFields({group}: {group: Group}) {
  const organization = useOrganization();
  const {data: releases} = useQuery(
    issueFirstLastReleaseQueryOptions({
      groupId: group.id,
      organizationSlug: organization.slug,
    })
  );

  return (
    <Fragment>
      <SidebarField label={t('Last seen')}>
        <InboxIssueSeen
          date={group.lastSeen}
          label={t('Last seen')}
          project={group.project}
          releaseVersion={releases?.lastRelease?.version}
        />
      </SidebarField>
      <SidebarField label={t('First seen')}>
        <InboxIssueSeen
          date={group.firstSeen}
          label={t('First seen')}
          project={group.project}
          releaseVersion={releases?.firstRelease?.version}
        />
      </SidebarField>
    </Fragment>
  );
}

const RELATED_SHOWN = 3;

function InboxIssueRelated({group}: Pick<InboxIssueSectionProps, 'group'>) {
  const organization = useOrganization();
  // The limit applies to each type. The endpoint lists issues matched by more types first.
  const {data, isPending, isError} = useQuery(
    relatedIssuesApiOptions({organization, groupId: group.id, limit: RELATED_SHOWN})
  );

  if (isPending) {
    return <Placeholder height="60px" />;
  }
  if (isError) {
    return <Text variant="muted">{t('Unable to load related resources')}</Text>;
  }

  // Investigations come before issues
  const rows = [
    ...data.investigations.map(({investigation, reason, hypothesisStatement}) => (
      <InboxIssueRelatedRow
        key={`investigation-${investigation.id}`}
        icon={<IconSeer size="sm" />}
        to={getInvestigationPath(organization.slug, investigation.id)}
        label={investigation.title}
        title={investigation.title}
        reason={reason ?? t('Hypothesis: %s', hypothesisStatement)}
      />
    )),
    ...data.data.map(({issue, relations}) => (
      <InboxIssueRelatedRow
        key={`issue-${issue.id}`}
        icon={<IconIssues size="sm" />}
        to={normalizeUrl(`/organizations/${organization.slug}/issues/${issue.id}/`)}
        label={`${issue.shortId} – ${issue.title}`}
        // Matches how the issue stream shows an issue: its type, then its message
        title={getTitle(issue).title ?? issue.title}
        message={getMessage(issue)}
        reason={relations.map(getRelationLabel).join(' · ')}
      />
    )),
  ].slice(0, RELATED_SHOWN);

  if (rows.length === 0) {
    // If we have no related resources that means either every relation type failed or wasn't applicable OR
    // at least one relation type worked but returned no results. Filter out investigations since they can't fail.
    const issueStatuses = data.meta.types
      .filter(meta => meta.type !== 'investigations')
      .map(meta => meta.status);
    const issueTypesFailed =
      issueStatuses.includes('unavailable') && !issueStatuses.includes('ok');
    return (
      <Text variant="muted">
        {issueTypesFailed
          ? t('Unable to load related resources')
          : t('No related resources')}
      </Text>
    );
  }

  return <Stack gap="md">{rows}</Stack>;
}

/**
 * Why the endpoint matched a related issue, for its tooltip.
 */
function getRelationLabel(relation: RelatedIssue['relations'][number]) {
  switch (relation.type) {
    case 'similar_stacktrace':
      return t('Similar stack trace (%s)', formatPercentage(relation.score, 0));
    case 'same_trace':
      return t('Same trace');
    case 'same_title':
      return t('Same title');
    case 'same_supergroup':
      return t('Same supergroup');
    case 'contributing':
      return t('Contributed to this alert');
  }
}

/**
 * A related issue or investigation. The row cuts off a long label, so its tooltip shows the
 * title, the message when there is one, and why it's related.
 */
function InboxIssueRelatedRow({
  icon,
  to,
  label,
  title,
  reason,
  message,
}: {
  icon: ReactNode;
  label: string;
  reason: string;
  title: string;
  to: string;
  message?: string;
}) {
  return (
    <Flex gap="sm" align="center" alignSelf="start" minWidth={0} maxWidth="100%">
      {linkProps => (
        <Tooltip
          skipWrapper
          maxWidth={350}
          aria-label={t('Issue preview')}
          title={
            <Stack gap="xs">
              <Text bold>
                <AnsiText>{title}</AnsiText>
              </Text>
              {message ? (
                <Text>
                  <AnsiText>{message}</AnsiText>
                </Text>
              ) : null}
              <Text variant="muted">{reason}</Text>
            </Stack>
          }
        >
          <Link {...linkProps} to={to}>
            {icon}
            <Text ellipsis>{label}</Text>
          </Link>
        </Tooltip>
      )}
    </Flex>
  );
}

function InboxIssueExternalLinks({
  group,
  event,
}: Pick<InboxIssueSectionProps, 'group' | 'event'>) {
  const externalIssues = useExternalIssueList({group, event});

  return (
    <SidebarField
      label={t('External links')}
      actions={<ExternalIssueListLinkButton {...externalIssues} />}
    >
      <ExternalIssueListContent {...externalIssues} />
    </SidebarField>
  );
}

interface SidebarFieldProps {
  children: React.ReactNode;
  label: string;
  actions?: React.ReactNode;
  leadingItems?: React.ReactNode;
}

function SidebarField({label, actions, leadingItems, children}: SidebarFieldProps) {
  return (
    <Stack gap="md">
      <Flex justify="between" align="center" gap="md">
        <Flex align="center" gap="md">
          {leadingItems}
          <Heading as="h3" size="md">
            {label}
          </Heading>
        </Flex>
        {actions}
      </Flex>
      <Container>{children}</Container>
    </Stack>
  );
}

function InboxIssueTelemetry({group, project, event}: InboxIssueSectionProps) {
  return (
    <IssueDetailsContextProvider scrollContext="pane">
      <Stack
        flex={1}
        background="secondary"
        css={theme => ({'--issue-details-inset': theme.space.xl})}
      >
        <EventDetailsHeader
          group={group}
          event={event}
          project={project}
          showSidebarToggle={false}
        />
        <Container padding="lg xl">
          {/* Retrying the preview's 404 here would make its loading spinner unmount this tab again. */}
          <GroupEventDetails retryOnMount={false} />
        </Container>
      </Stack>
    </IssueDetailsContextProvider>
  );
}
