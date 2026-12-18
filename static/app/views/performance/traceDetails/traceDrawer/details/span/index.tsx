import {Fragment, useEffect, useMemo} from 'react';
import {useTheme, type Theme} from '@emotion/react';
import {IconBroadcast} from '@sentry/icons/broadcast';
import type {Location} from 'history';

import {Tooltip} from '@sentry/scraps/tooltip';

import {EventAttachments} from 'sentry/components/events/eventAttachments';
import {EventViewHierarchy} from 'sentry/components/events/eventViewHierarchy';
import {
  useSpanProfileDetails,
  type SpanProfileDetailsMetadata,
} from 'sentry/components/events/interfaces/spans/spanProfileDetails';
import {EventRRWebIntegration} from 'sentry/components/events/rrwebIntegration';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {
  EntryType,
  type EntryBreadcrumbs,
  type EventTransaction,
} from 'sentry/types/event';
import type {NewQuery} from 'sentry/types/organization';
import type {PlatformKey} from 'sentry/types/platform';
import type {Project} from 'sentry/types/project';
import {TraceItemDataset} from 'sentry/types/traceItem';
import {LogsAnalyticsPageSource} from 'sentry/utils/analytics/logsAnalyticsEvent';
import {defined} from 'sentry/utils/defined';
import {EventView} from 'sentry/utils/discover/eventView';
import {getAttributeValue} from 'sentry/utils/fields/getAttributeValue';
import {MutableSearch} from 'sentry/utils/tokenizeSearch';
import {useLocation} from 'sentry/utils/useLocation';
import {useProjects} from 'sentry/utils/useProjects';
import {
  LogsPageDataProvider,
  useLogsPageDataQueryResult,
} from 'sentry/views/explore/contexts/logs/logsPageData';
import {
  getScalarAttributeValue,
  useTraceItemDetails,
  type TraceItemAttributeScalarValue,
  type TraceItemDetailsResponse,
} from 'sentry/views/explore/hooks/useTraceItemDetails';
import {LogsQueryParamsProvider} from 'sentry/views/explore/logs/logsQueryParamsProvider';
import {ProfileGroupProvider} from 'sentry/views/explore/profiling/profileGroupProvider';
import {
  ProfileContext,
  ProfilesProvider,
} from 'sentry/views/explore/profiling/profilesProvider';
import {useSpansDataset} from 'sentry/views/explore/spans/spansQueryParams';
import {useSpansQueryWithoutPageFilters} from 'sentry/views/insights/common/queries/useSpansQuery';
import {getIsAiGenerationNode} from 'sentry/views/insights/pages/agents/utils/aiTraceNodes';
import {traceAnalytics} from 'sentry/views/performance/traceDetails/traceAnalytics';
import {useTransaction} from 'sentry/views/performance/traceDetails/traceApi/useTransaction';
import {IssueList} from 'sentry/views/performance/traceDetails/traceDrawer/details/issues/issues';
import {TraceDrawerComponents} from 'sentry/views/performance/traceDetails/traceDrawer/details/styles';
import {BreadCrumbs} from 'sentry/views/performance/traceDetails/traceDrawer/details/transaction/sections/breadCrumbs';
import {ReplayPreview} from 'sentry/views/performance/traceDetails/traceDrawer/details/transaction/sections/replayPreview';
import type {TraceTreeNodeDetailsProps} from 'sentry/views/performance/traceDetails/traceDrawer/tabs/traceTreeNodeDetails';
import {isEAPSpanNode} from 'sentry/views/performance/traceDetails/traceGuards';
import type {TraceTree} from 'sentry/views/performance/traceDetails/traceModels/traceTree';
import type {EapSpanNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/eapSpanNode';
import {TraceNode} from 'sentry/views/performance/traceDetails/traceModels/traceTreeNode/traceNode';

import {LogDetails} from './components/logDetails';
import {ProfileDetails} from './components/profileDetails';
import {AIInputSection} from './eapSections/aiInput';
import {AIIOAlert} from './eapSections/aiIOAlert';
import {AIOutputSection} from './eapSections/aiOutput';
import {AttributesSection} from './eapSections/attributes';
import {CacheLifecycleSection} from './eapSections/cacheLifecycle';
import {Contexts} from './eapSections/contexts';
import {SpanDescription as EAPSpanDescription} from './eapSections/description';
import {MCPInputSection} from './eapSections/mcpInput';
import {MCPOutputSection} from './eapSections/mcpOutput';
import {ServerRenderingSection} from './eapSections/serverRendering';
import {TraceSpanLinks} from './eapSections/traceSpanLinks';
import {HttpErrorCard} from './sections/httpErrorCard';

export function useAvgSpanDuration(
  span: TraceTree.EAPSpan | undefined,
  location: Location
): number | undefined {
  const dataset = useSpansDataset();

  const eventView = useMemo(() => {
    const search = new MutableSearch('');

    search.addFilterValue('span.op', span?.op ?? '');
    search.addFilterValue('span.description', span?.description ?? '');

    const discoverQuery: NewQuery = {
      id: undefined,
      name: 'Trace View - Span Avg Duration',
      fields: ['avg(span.duration)'],
      query: search.formatString(),
      projects: span ? [span.project_id] : [],
      version: 2,
      range: '24h',
      dataset,
    };

    return EventView.fromNewQueryWithLocation(discoverQuery, location);
  }, [span, location, dataset]);

  const result = useSpansQueryWithoutPageFilters({
    enabled: !!span?.description && !!span?.op,
    eventView,
    initialData: [],
    referrer: 'api.explore.spans-aggregates-table', // TODO: replace with trace span details referrer
  });

  return result.data?.[0]?.['avg(span.duration)'];
}

// Each ID goes into the logs query string twice, so a large subtree would make the
// request URL too long.
const MAX_DESCENDANT_LOG_SPANS = 100;

function getLogsSpanScope(node: EapSpanNode, project: Project | undefined) {
  const descendants = node.findAllChildren(isEAPSpanNode);
  if (!descendants.length || descendants.length > MAX_DESCENDANT_LOG_SPANS) {
    return {
      descendantSpanIds: undefined,
      projectIds: project ? [Number(project.id)] : undefined,
    };
  }

  // Child spans can belong to other services, so the query needs their projects too.
  const projectIds = new Set([node.value.project_id]);
  for (const descendant of descendants) {
    projectIds.add(descendant.value.project_id);
  }
  return {
    descendantSpanIds: descendants.map(descendant => descendant.id),
    projectIds: [...projectIds],
  };
}

type EAPSpanNodeDetailsProps = TraceTreeNodeDetailsProps<EapSpanNode>;

export function EAPSpanNodeDetails(props: EAPSpanNodeDetailsProps) {
  const {node, organization, traceId} = props;
  const location = useLocation();
  const {projects} = useProjects();
  const theme = useTheme();

  const profileId = node.profileId;
  const profilerId = node.profilerId;

  const profileMeta = useMemo(() => {
    if (profileId) {
      return profileId;
    }

    if (profilerId) {
      return {
        profiler_id: profilerId,
        start: new Date(node.value.start_timestamp * 1000).toISOString(),
        end: new Date(node.value.end_timestamp * 1000).toISOString(),
      };
    }

    return '';
  }, [node.value.end_timestamp, node.value.start_timestamp, profileId, profilerId]);

  const project = projects.find(proj => proj.slug === node.projectSlug);
  const logsSpanScope = useMemo(() => getLogsSpanScope(node, project), [node, project]);

  const issues = node.uniqueIssues;

  const {
    data: traceItemData,
    isPending: isTraceItemPending,
    isError: isTraceItemError,
  } = useTraceItemDetails({
    traceItemId: node.value.event_id,
    projectId: node.value.project_id.toString(),
    traceId: node.extra?.replayTraceSlug ?? traceId,
    traceItemType: TraceItemDataset.SPANS,
    referrer: 'api.trace-view.span-detail',
    timestamp: node.value.start_timestamp,
    enabled: true,
  });

  // EAP spans with is_transaction=false don't have an associated transaction_id that maps to the nodestore transaction.
  // In that case we use the transaction id attached to the direct parent EAP span where is_transaction=true.
  const transaction_event_id =
    node.value.transaction_id ?? node.findParentEapTransaction()?.value.transaction_id;
  const {data: eventTransaction, isLoading: isEventTransactionLoading} = useTransaction({
    event_id: transaction_event_id,
    project_slug: node.value.project_slug,
    organization,
  });

  const avgSpanDuration = useAvgSpanDuration(node.value, location);

  if (isTraceItemPending || isEventTransactionLoading) {
    return <LoadingIndicator />;
  }

  // We ignore the error from the transaction detail query because it's not critical for EAP span details.
  if (isTraceItemError) {
    return <LoadingError message={t('Failed to fetch span details')} />;
  }

  return (
    <ProfilesProvider
      orgSlug={organization.slug}
      projectSlug={project?.slug ?? ''}
      profileMeta={profileMeta}
    >
      <ProfileContext.Consumer>
        {profiles => (
          <ProfileGroupProvider
            type="flamechart"
            input={profiles?.type === 'resolved' ? profiles.data : null}
            traceID={profileId ?? profilerId ?? ''}
          >
            <LogsQueryParamsProvider
              analyticsPageSource={LogsAnalyticsPageSource.TRACE_DETAILS}
              source="state"
              freeze={{span: {traceId: props.traceId, spanId: node.id, ...logsSpanScope}}}
            >
              <LogsPageDataProvider>
                <EAPSpanNodeDetailsContent
                  {...props}
                  traceItemData={traceItemData}
                  eventTransaction={eventTransaction}
                  avgSpanDuration={avgSpanDuration}
                  project={project}
                  issues={issues}
                  location={location}
                  theme={theme}
                />
              </LogsPageDataProvider>
            </LogsQueryParamsProvider>
          </ProfileGroupProvider>
        )}
      </ProfileContext.Consumer>
    </ProfilesProvider>
  );
}

function EAPSpanNodeDetailsContent({
  node,
  organization,
  onTabScrollToNode,
  project,
  issues,
  location,
  theme,
  hideNodeActions,
  initiallyCollapseAiIO,
  traceItemData,
  eventTransaction,
  avgSpanDuration,
  traceId,
  tree,
}: EAPSpanNodeDetailsProps & {
  avgSpanDuration: number | undefined;
  eventTransaction: EventTransaction | undefined;
  issues: TraceTree.TraceIssue[];
  location: Location;
  project: Project | undefined;
  theme: Theme;
  traceItemData: TraceItemDetailsResponse;
}) {
  const attributes = traceItemData.attributes;

  const attributesMap = useMemo(
    () =>
      attributes.reduce<Record<string, TraceItemAttributeScalarValue>>(
        (acc, attribute) => {
          acc[attribute.name] = getScalarAttributeValue(attribute);
          return acc;
        },
        {}
      ),
    [attributes]
  );

  const links = traceItemData.links;
  const isTransaction = node.value.is_transaction;

  // Contexts, breadcrumbs, and extra exist in traceItemData as of Aug 6 2026. Fall back to
  // eventTransaction for older data. eventTransaction use can be removed once we're past the
  // retention window.
  const contexts = traceItemData.event?.contexts ?? eventTransaction?.contexts;
  const extra = traceItemData.event?.extra ?? eventTransaction?.context;
  const breadcrumbs =
    traceItemData.event?.breadcrumbs ??
    eventTransaction?.entries.find(
      (entry): entry is EntryBreadcrumbs => entry.type === EntryType.BREADCRUMBS
    )?.data;

  const traceBounds = useMemo(() => {
    const traceNode = node.findParent(parent => parent instanceof TraceNode);
    if (!traceNode) {
      return null;
    }
    let start = Number.POSITIVE_INFINITY;
    let end = Number.NEGATIVE_INFINITY;
    traceNode.forEachChild(child => {
      if (child.extra?.replayTraceSlug !== node.extra?.replayTraceSlug) {
        return;
      }
      start = Math.min(start, child.space[0]);
      end = Math.max(end, child.space[0] + child.space[1]);
    });
    return {start: start - node.clockDriftOffsetMs, end: end - node.clockDriftOffsetMs};
  }, [node]);

  const threadIdAttribute = attributesMap['thread.id'];
  const threadId =
    typeof threadIdAttribute === 'string' || typeof threadIdAttribute === 'number'
      ? String(threadIdAttribute)
      : undefined;

  const span = useMemo(() => {
    return {
      span_id: node.value.event_id,
      start_timestamp: node.value.start_timestamp,
      end_timestamp: node.value.end_timestamp,
      thread_id: threadId,
    };
  }, [node, threadId]);

  const profileMetadata = useMemo<SpanProfileDetailsMetadata>(() => {
    const platform = attributesMap.platform;
    const sdkName = attributesMap['sdk.name'];
    const sdkVersion = attributesMap['sdk.version'];
    const release = attributesMap.release;
    const deviceArch = attributesMap['device.arch'];

    return {
      deviceArch: typeof deviceArch === 'string' ? deviceArch : undefined,
      endTimestamp: node.value.end_timestamp,
      platform:
        typeof platform === 'string' ? (platform as PlatformKey) : project?.platform,
      profileId: node.profileId,
      profileStartTimestamp:
        eventTransaction?.startTimestamp ??
        (node.value.is_transaction
          ? node.value.start_timestamp
          : node.findParentEapTransaction()?.startTimestamp),
      profilerId: node.profilerId,
      projectId: String(node.value.project_id),
      projectSlug: node.value.project_slug,
      release:
        eventTransaction?.release ??
        (typeof release === 'string'
          ? ({version: release} as NonNullable<EventTransaction['release']>)
          : undefined),
      sdkName: typeof sdkName === 'string' ? sdkName : node.sdkName,
      sdkVersion: typeof sdkVersion === 'string' ? sdkVersion : undefined,
      startTimestamp: node.value.start_timestamp,
      traceId,
      transactionId: node.transactionId,
      transactionSpanId: node.transactionSpanId,
    };
  }, [attributesMap, eventTransaction, node, project?.platform, traceId]);

  const {profile, frames} = useSpanProfileDetails(organization, profileMetadata, span);
  const logsQueryResult = useLogsPageDataQueryResult();
  const hasProfileDetails = defined(profile) && frames.length > 0;
  const hasLogDetails = (logsQueryResult?.data?.length ?? 0) > 0;

  useEffect(() => {
    if (hasProfileDetails || hasLogDetails) {
      traceAnalytics.trackEAPSpanHasDetails(
        organization,
        hasProfileDetails,
        hasLogDetails
      );
    }
  }, [hasProfileDetails, hasLogDetails, organization]);

  const genAiOperationType = attributesMap['gen_ai.operation.type'];
  useEffect(() => {
    // Skip when rendered outside the waterfall drawer (e.g. the AI tab and
    // conversations views render the same details with node actions hidden).
    if (hideNodeActions) {
      return;
    }
    if (typeof genAiOperationType === 'string' && genAiOperationType) {
      traceAnalytics.trackGenAISpanDetailsViewed(organization, genAiOperationType);
    }
  }, [genAiOperationType, organization, hideNodeActions]);

  const isSdkSentStreamedSpan =
    // Sent by span-streaming-configured SDKs to explicitly indicate a streamed span:
    attributesMap.trace_lifecycle === 'stream' ||
    // If the attribute is not set, we fall back to infer the original span type from other attributes:
    (!attributesMap.trace_lifecycle &&
      // The presence of this attribute indicates that the EAP span was sent as a v2 span
      // from SDKs rather than an SDK-sent transaction converted to EAP spans during ingestion.
      attributesMap.observed_timestamp_nanos &&
      // Furthermore, to distinguish between v2 and v1 web vital spans, we can check that the old
      // report_event only sent on v1 spans attribute is undefined
      !attributesMap.report_event);

  return (
    <TraceDrawerComponents.DetailContainer>
      <TraceDrawerComponents.HeaderContainer>
        <TraceDrawerComponents.Title>
          <TraceDrawerComponents.LegacyTitleText>
            <TraceDrawerComponents.TitleText>
              {t('Span')}
              {isSdkSentStreamedSpan && (
                <Fragment>
                  {' '}
                  <Tooltip title={t('Streamed Span')}>
                    <IconBroadcast size="xs" />
                  </Tooltip>
                </Fragment>
              )}
            </TraceDrawerComponents.TitleText>
            <TraceDrawerComponents.SubtitleWithCopyButton
              subTitle={`ID: ${node.id}`}
              clipboardText={node.id}
            />
          </TraceDrawerComponents.LegacyTitleText>
        </TraceDrawerComponents.Title>
        {!hideNodeActions && (
          <TraceDrawerComponents.NodeActions
            node={node}
            organization={organization}
            onTabScrollToNode={onTabScrollToNode}
            showJSONLink={isTransaction}
            profileId={node.profileId}
            profilerId={node.profilerId}
            threadId={threadId}
          />
        )}
      </TraceDrawerComponents.HeaderContainer>
      <TraceDrawerComponents.BodyContainer>
        {issues.length > 0 ? (
          <IssueList organization={organization} issues={issues} node={node} />
        ) : null}
        {issues.length === 0 ? <HttpErrorCard node={node} /> : null}
        <EAPSpanDescription
          node={node}
          project={project}
          organization={organization}
          location={location}
          attributes={attributes}
          avgSpanDuration={avgSpanDuration}
          hideNodeActions={hideNodeActions}
        />
        <CacheLifecycleSection
          node={node}
          attributes={attributes}
          links={links}
          location={location}
          organization={organization}
          tree={tree}
          onTabScrollToNode={onTabScrollToNode}
        />
        <ServerRenderingSection
          node={node}
          attributes={attributes}
          links={links}
          location={location}
          organization={organization}
          tree={tree}
          onTabScrollToNode={onTabScrollToNode}
        />
        <AIIOAlert node={node} attributes={attributes} />
        <AIInputSection
          node={node}
          attributes={attributes}
          initialCollapse={initiallyCollapseAiIO && getIsAiGenerationNode(node)}
        />
        <AIOutputSection
          node={node}
          attributes={attributes}
          initialCollapse={initiallyCollapseAiIO && getIsAiGenerationNode(node)}
        />
        <MCPInputSection node={node} attributes={attributes} />
        <MCPOutputSection node={node} attributes={attributes} />
        <AttributesSection
          node={node}
          attributes={attributes}
          theme={theme}
          location={location}
          organization={organization}
          project={project}
        />

        {isTransaction && (contexts || extra) ? (
          <Contexts contexts={contexts} extra={extra} project={project} />
        ) : null}

        <LogDetails />

        {links?.length ? (
          <TraceSpanLinks
            tree={tree}
            node={node}
            links={links}
            theme={theme}
            location={location}
            organization={organization}
            traceId={node.extra?.replayTraceSlug ?? traceId}
            onTabScrollToNode={onTabScrollToNode}
          />
        ) : null}

        {organization.features.includes('profiling') ? (
          <ProfileDetails
            organization={organization}
            metadata={profileMetadata}
            span={span}
          />
        ) : null}

        {isTransaction ? (
          <ReplayPreview
            replayId={
              getAttributeValue(attributes, 'replay.id', 'string') ||
              getAttributeValue(attributes, 'replayId', 'string')
            }
            eventTimestampMs={Math.floor(node.value.start_timestamp * 1000)}
            organization={organization}
          />
        ) : null}

        {isTransaction && eventTransaction && project ? (
          <EventAttachments
            event={eventTransaction}
            project={project}
            group={undefined}
          />
        ) : null}

        {isTransaction && breadcrumbs ? (
          <BreadCrumbs
            breadcrumbs={breadcrumbs}
            traceStart={traceBounds?.start}
            traceEnd={traceBounds?.end}
          />
        ) : null}

        {isTransaction && eventTransaction && project ? (
          <EventViewHierarchy
            event={eventTransaction}
            project={project}
            disableCollapsePersistence
          />
        ) : null}

        {isTransaction && eventTransaction?.projectSlug ? (
          <EventRRWebIntegration
            event={eventTransaction}
            orgId={organization.slug}
            projectSlug={eventTransaction.projectSlug}
            disableCollapsePersistence
          />
        ) : null}
      </TraceDrawerComponents.BodyContainer>
    </TraceDrawerComponents.DetailContainer>
  );
}
