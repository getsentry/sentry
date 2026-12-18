import {Fragment, useMemo, useState} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {IconSeer} from '@sentry/icons/seer';
import {Token} from '@sentry/search-syntax/tokens';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import type {LocationDescriptor} from 'history';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {InfoTip} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {Feature} from 'sentry/components/acl/feature';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {AnnotatedText} from 'sentry/components/events/meta/annotatedText';
import {GroupList} from 'sentry/components/issues/groupList';
import {Placeholder} from 'sentry/components/placeholder';
import {ProvidedFormattedQuery} from 'sentry/components/searchQueryBuilder/formattedQuery';
import {parseSearch} from 'sentry/components/searchSyntax/parser';
import {treeResultLocator} from 'sentry/components/searchSyntax/utils';
import {KeyValueTableCard} from 'sentry/components/tables/keyValueTable/keyValueTableCard';
import {t} from 'sentry/locale';
import type {Event, EventOccurrence} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {
  MetricCondition,
  MetricDetectorConfig,
  SnubaQuery,
  SnubaQueryDataSource,
} from 'sentry/types/workflowEngine/detectors';
import {defined} from 'sentry/utils/defined';
import {SavedQueryDatasets} from 'sentry/utils/discover/savedQueryDatasets';
import {getExactDuration} from 'sentry/utils/duration/getExactDuration';
import {useOrganization} from 'sentry/utils/useOrganization';
import {calculateStartOfInterval} from 'sentry/views/detectors/components/details/common/buildDetectorZoomQuery';
import {getConditionDescription} from 'sentry/views/detectors/components/details/metric/detect';
import {getDetectorOpenInDestination} from 'sentry/views/detectors/components/details/metric/getDetectorOpenInDestination';
import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {getDetectorDataset} from 'sentry/views/detectors/datasetConfig/getDetectorDataset';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';
import {
  useEventOpenPeriod,
  useOpenPeriods,
} from 'sentry/views/detectors/hooks/useOpenPeriods';
import {getMetricDetectorSuffix} from 'sentry/views/detectors/utils/metricDetectorSuffix';
import {makeDiscoverPathname} from 'sentry/views/discover/pathnames';
import {
  investigationCandidatesQueryOptions,
  getInvestigationDetailQueryOptions,
  workflowPollInterval,
  useLaunchInvestigationMutation,
} from 'sentry/views/investigations/api';
import {getWorkflowStatusBlock} from 'sentry/views/investigations/statusBlock/getSeerStatusBlock';
import {SeerStatusBlock} from 'sentry/views/investigations/statusBlock/seerStatusBlock';
import type {MetricOpenPeriodInvestigationSource} from 'sentry/views/investigations/types';
import {
  getInvestigationPath,
  useInvestigationsEnabled,
} from 'sentry/views/investigations/utils';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';

import {AttributeComparisonSection} from './attributeComparisonSection';
import {OpenPeriodTimelineSection} from './openPeriodTimelineSection';

interface MetricDetectorEvidenceData {
  /**
   * The triggered conditions that caused the occurrence to be created
   */
  conditions: MetricCondition[];
  /**
   * The detector configuration at the time that the occurrence was created
   */
  config: MetricDetectorConfig;
  /**
   * The data source at the time that the occurrence was created
   */
  dataSources: [SnubaQueryDataSource];
  /**
   * The evaluated value when the occurrence was created
   */
  value:
    | number
    | null
    // XXX: Anomaly detectors will store an object here with other data necessary for processing
    | {value: number | null};
}

interface MetricDetectorTriggeredSectionProps {
  event: Event;
  group: Group;
}

function isMetricDetectorEvidenceData(
  evidenceData?: EventOccurrence['evidenceData']
): evidenceData is MetricDetectorEvidenceData {
  if (
    !defined(evidenceData) ||
    !('dataSources' in evidenceData) ||
    !Array.isArray(evidenceData.dataSources) ||
    evidenceData.dataSources.length === 0
  ) {
    return false;
  }

  const dataSource = evidenceData.dataSources[0];

  return 'type' in dataSource && dataSource.type === 'snuba_query_subscription';
}

interface RelatedIssuesProps {
  aggregate: string;
  end: string;
  environment: string | undefined;
  eventDateCreated: string | undefined;
  projectId: string | number;
  query: string;
  start: string;
}

function getFormattedEvaluatedValue({
  aggregate,
  detectionType,
  value,
}: {
  aggregate: string;
  detectionType: MetricDetectorConfig['detectionType'];
  value: number | null;
}): string | null {
  if (value === null) {
    return null;
  }

  const unitSuffix = getMetricDetectorSuffix(detectionType, aggregate);
  return `${value.toLocaleString()}${unitSuffix}`;
}

/**
 * Issues list does not support AND/OR in the query, but Discover does.
 */
function BooleanLogicError({discoverUrl}: {discoverUrl: LocationDescriptor}) {
  return (
    <Alert.Container>
      <Alert
        variant="info"
        trailingItems={
          <Feature features="discover-basic">
            <LinkButton variant="secondary" size="xs" to={discoverUrl}>
              {t('Open in Explore')}
            </LinkButton>
          </Feature>
        }
      >
        {t('Contributing issues unavailable for this detector.')}{' '}
        <InfoTip
          title={t(
            'Issues do not support AND/OR queries. Modify your query to see contributing issues.'
          )}
          size="xs"
        />
      </Alert>
    </Alert.Container>
  );
}

function ContributingIssues({
  projectId,
  query,
  eventDateCreated,
  aggregate,
  end,
  environment,
  start,
}: RelatedIssuesProps) {
  const organization = useOrganization();

  const queryContainsBooleanLogic = useMemo(() => {
    try {
      return treeResultLocator<boolean>({
        tree: parseSearch(query) ?? [],
        noResultValue: false,
        visitorTest: ({token, returnResult}) => {
          return token.type === Token.LOGIC_BOOLEAN ? returnResult(true) : null;
        },
      });
    } catch {
      return false;
    }
  }, [query]);

  if (!eventDateCreated) {
    return null;
  }

  const queryParams = {
    project: projectId,
    query: `issue.type:error ${query}`,
    start,
    end,
    ...(environment ? {environment} : {}),
    limit: 5,
    sort: aggregate === 'count_unique(user)' ? 'user' : 'freq',
    groupStatsPeriod: 'auto',
  };

  const discoverUrl: LocationDescriptor = {
    pathname: makeDiscoverPathname({organization, path: '/results/'}),
    query: {
      query,
      dataset: SavedQueryDatasets.ERRORS,
      start,
      end,
      ...(environment ? {environment} : {}),
    },
  };

  return (
    <FoldSection
      sectionKey="contributing_issues"
      title={t('Contributing Issues')}
      actions={
        queryContainsBooleanLogic ? null : (
          <LinkButton
            size="xs"
            to={{
              pathname: `/organizations/${organization.slug}/issues/`,
              query: queryParams,
            }}
          >
            {t('View All')}
          </LinkButton>
        )
      }
    >
      <GroupListWrapper>
        {queryContainsBooleanLogic ? (
          <BooleanLogicError discoverUrl={discoverUrl} />
        ) : (
          <GroupList
            queryParams={queryParams}
            canSelectGroups={false}
            withPagination={false}
            source="metric-issue-contributing-issues"
            numPlaceholderRows={3}
          />
        )}
      </GroupListWrapper>
    </FoldSection>
  );
}

function OpenInDestinationButton({
  snubaQuery,
  projectId,
  start,
  end,
}: {
  end: string;
  projectId: string | number;
  snubaQuery: SnubaQuery;
  start: string;
}) {
  const organization = useOrganization();
  const destination = getDetectorOpenInDestination({
    organization,
    projectId,
    snubaQuery,
    start,
    end,
  });

  if (!destination) {
    return null;
  }

  return (
    <LinkButton size="xs" to={destination.to}>
      {destination.buttonText}
    </LinkButton>
  );
}

function TriggeredConditionDetails({
  evidenceData,
  eventDateCreated,
  eventId,
  groupId,
  projectId,
}: {
  eventDateCreated: string | undefined;
  eventId: string;
  evidenceData: MetricDetectorEvidenceData;
  groupId: string;
  projectId: string | number;
}) {
  const {conditions, dataSources, value} = evidenceData;
  const dataSource = dataSources[0];
  const snubaQuery = dataSource?.queryObj?.snubaQuery;
  const triggeredCondition = conditions.reduce<MetricCondition | undefined>(
    (max, c) => (!max || c.conditionResult > max.conditionResult ? c : max),
    undefined
  );
  const [fallbackEndDate] = useState(() => new Date().toISOString());
  const detectionType = evidenceData.config?.detectionType ?? 'static';
  const {data: openPeriod, isLoading: isOpenPeriodLoading} = useEventOpenPeriod({
    groupId,
    eventId,
  });
  const endDate = openPeriod?.end ?? fallbackEndDate;

  if (!triggeredCondition || !snubaQuery || !eventDateCreated) {
    return null;
  }

  const detectorDataset = getDetectorDataset(snubaQuery.dataset, snubaQuery.eventTypes);
  const datasetConfig = getDatasetConfig(detectorDataset);
  const showContributingIssues =
    detectorDataset === DetectorDataset.ERRORS ||
    detectorDataset === DetectorDataset.RELEASES;
  const issueSearchQuery = datasetConfig.toSnubaQueryString?.(snubaQuery) ?? '';
  const formattedEvaluatedValue = getFormattedEvaluatedValue({
    value: defined(value) && typeof value === 'object' ? value.value : value,
    aggregate: snubaQuery.aggregate,
    detectionType,
  });
  const startDate = calculateStartOfInterval({
    openPeriodStart: openPeriod?.start ?? eventDateCreated,
    timeWindow: snubaQuery.timeWindow,
  }).toISOString();

  return (
    <Fragment>
      <FoldSection
        title="Triggered Condition"
        sectionKey="triggered_condition"
        actions={
          isOpenPeriodLoading ? null : (
            <OpenInDestinationButton
              snubaQuery={snubaQuery}
              projectId={projectId}
              start={startDate}
              end={endDate}
            />
          )
        }
      >
        <KeyValueTableCard
          variant="label"
          contentItems={[
            {key: 'dataset', value: datasetConfig.name, subject: t('Dataset')},
            {
              key: 'aggregate',
              value: datasetConfig.fromApiAggregate(snubaQuery.aggregate),
              subject: t('Aggregate'),
            },
            ...(snubaQuery.environment
              ? [
                  {
                    key: 'environment',
                    value: snubaQuery.environment,
                    subject: t('Environment'),
                  },
                ]
              : []),
            ...(snubaQuery.query
              ? [
                  {
                    key: 'query',
                    value: (
                      <Text size="md">
                        <ProvidedFormattedQuery query={snubaQuery.query} />
                      </Text>
                    ),
                    subject: t('Query'),
                  },
                ]
              : []),
            {
              key: 'interval',
              value: getExactDuration(snubaQuery.timeWindow),
              subject: t('Interval'),
            },
            {
              key: 'condition',
              value: getConditionDescription({
                aggregate: snubaQuery.aggregate,
                condition: triggeredCondition,
                config: evidenceData.config ?? {detectionType: 'static'},
              }),
              subject: t('Condition'),
            },
            ...(formattedEvaluatedValue
              ? [
                  {
                    key: 'value',
                    value: formattedEvaluatedValue,
                    subject: t('Evaluated Value'),
                  },
                ]
              : []),
          ].map(item => ({item}))}
        />
      </FoldSection>
      <OpenPeriodTimelineSection eventId={eventId} groupId={groupId} />
      {detectorDataset === DetectorDataset.SPANS && openPeriod && (
        <AttributeComparisonSection
          snubaQuery={snubaQuery}
          openPeriodStart={startDate}
          openPeriodEnd={endDate}
          projectId={projectId}
          isOpenPeriodLoading={isOpenPeriodLoading}
        />
      )}
      {showContributingIssues &&
        (isOpenPeriodLoading ? (
          <FoldSection title={t('Contributing Issues')} sectionKey="contributing_issues">
            <Placeholder height="200px" />
          </FoldSection>
        ) : (
          <ContributingIssues
            projectId={projectId}
            query={issueSearchQuery}
            eventDateCreated={eventDateCreated}
            aggregate={snubaQuery.aggregate}
            environment={snubaQuery.environment}
            start={startDate}
            end={endDate}
          />
        ))}
    </Fragment>
  );
}

const GroupListWrapper = styled('div')`
  margin-top: ${p => p.theme.space.md};
`;

function SeerInvestigationSection({
  eventId,
  groupId,
}: {
  eventId: string;
  groupId: string;
}) {
  const organization = useOrganization();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const eventOpenPeriodQuery = useEventOpenPeriod({groupId, eventId});
  const shouldLoadLatest =
    eventOpenPeriodQuery.isSuccess && eventOpenPeriodQuery.data === null;
  const groupOpenPeriodsQuery = useOpenPeriods(
    {groupId, limit: 1},
    {enabled: shouldLoadLatest}
  );
  const openPeriod = eventOpenPeriodQuery.data ?? groupOpenPeriodsQuery.data?.[0] ?? null;
  const isOpenPeriodError =
    eventOpenPeriodQuery.isError || (shouldLoadLatest && groupOpenPeriodsQuery.isError);
  const source = useMemo<MetricOpenPeriodInvestigationSource | null>(
    () =>
      openPeriod
        ? {type: 'metric_open_period', ref: {groupId, openPeriodId: openPeriod.id}}
        : null,
    [groupId, openPeriod]
  );
  const candidateOptions = investigationCandidatesQueryOptions({
    organizationSlug: organization.slug,
    sources: source ? [source] : [],
  });
  const {data: candidate, isError: isCandidateError} = useQuery({
    ...candidateOptions,
    enabled: source !== null,
    select: response => response.json.items[0],
  });
  const workflowNotebookId = candidate?.workflowInvestigationId;
  const workflow = useQuery({
    ...getInvestigationDetailQueryOptions(
      organization.slug,
      workflowNotebookId ?? 'disabled'
    ),
    enabled: Boolean(workflowNotebookId),
    select: response => response.json.workflowReport,
    refetchInterval: query => workflowPollInterval(query.state.data?.json),
    refetchOnWindowFocus: 'always',
  });

  const launchMutation = useLaunchInvestigationMutation(
    organization.slug,
    {
      onSuccess: notebook => {
        void queryClient.invalidateQueries({queryKey: candidateOptions.queryKey});
        navigate(getInvestigationPath(organization.slug, notebook.id));
      },
      onError: () => toast.error(t('Unable to launch investigation. Please try again.')),
    },
    2
  );

  if (
    source === null ||
    !candidate ||
    candidate.status === 'unavailable' ||
    isOpenPeriodError ||
    isCandidateError
  ) {
    return null;
  }

  const workflowButton = workflowNotebookId ? (
    <LinkButton
      variant="primary"
      to={getInvestigationPath(organization.slug, workflowNotebookId)}
    >
      {t('View Investigation')}
    </LinkButton>
  ) : (
    <Button
      variant="primary"
      busy={launchMutation.isPending}
      onClick={() => launchMutation.mutate(source)}
    >
      {t('Launch Investigation')}
    </Button>
  );

  return (
    <FoldSection
      title={
        <Flex align="center" gap="xs">
          <IconSeer aria-hidden size="sm" />
          <Text size="lg">{t('Seer Investigation')}</Text>
        </Flex>
      }
      titleLabel={t('Seer Investigation')}
      sectionKey="seer_investigation"
    >
      <Stack gap="xl">
        {workflow.data ? (
          <SeerStatusBlock
            {...getWorkflowStatusBlock(workflow.data, workflow.dataUpdatedAt)}
          />
        ) : workflowNotebookId ? null : (
          <Text size="md" variant="muted">
            {t(
              'Launch a Seer investigation to understand what happened, identify what drove the breach, and get evidence-backed next steps.'
            )}
          </Text>
        )}
        <Flex>{workflowButton}</Flex>
      </Stack>
    </FoldSection>
  );
}

export function MetricIssueSeerInvestigationSection({
  group,
  event,
}: MetricDetectorTriggeredSectionProps) {
  const investigationsEnabled = useInvestigationsEnabled();
  if (!investigationsEnabled) {
    return null;
  }

  return <SeerInvestigationSection eventId={event.eventID} groupId={group.id} />;
}

export function MetricDetectorTriggeredSection({
  group,
  event,
}: MetricDetectorTriggeredSectionProps) {
  const evidenceData = event.occurrence?.evidenceData;

  if (!isMetricDetectorEvidenceData(evidenceData)) {
    return null;
  }

  const message = event.occurrence?.subtitle;

  return (
    <Fragment>
      {message && (
        <FoldSection title="Message" sectionKey="message">
          <AnnotatedText value={message} />
        </FoldSection>
      )}
      <ErrorBoundary mini>
        <TriggeredConditionDetails
          evidenceData={evidenceData}
          eventDateCreated={event.dateCreated}
          eventId={event.eventID}
          groupId={group.id}
          projectId={event.projectID}
        />
      </ErrorBoundary>
    </Fragment>
  );
}
