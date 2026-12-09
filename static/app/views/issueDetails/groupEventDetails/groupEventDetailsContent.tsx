import {Fragment, lazy, useMemo, useRef} from 'react';

import {Feature} from 'sentry/components/acl/feature';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {getOrderedContextItems} from 'sentry/components/events/contexts/contextItems';
import {EntryErrorBoundary} from 'sentry/components/events/entryErrorBoundary';
import {EventFlamegraph} from 'sentry/components/events/eventFlamegraph';
import {EventHydrationDiff} from 'sentry/components/events/eventHydrationDiff';
import {EventProcessingErrors} from 'sentry/components/events/eventProcessingErrors';
import {EventReplay} from 'sentry/components/events/eventReplay';
import {EventStackTrace} from 'sentry/components/events/eventStackTrace';
import {EventRegressionSummary} from 'sentry/components/events/eventStatisticalDetector/eventRegressionSummary';
import {ScreenshotDataSection} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/screenshotDataSection';
import {EventViewHierarchy} from 'sentry/components/events/eventViewHierarchy';
import {HighlightsDataSection} from 'sentry/components/events/highlights/highlightsDataSection';
import {HighlightsIconSummary} from 'sentry/components/events/highlights/highlightsIconSummary';
import {DebugMetaSearchProvider} from 'sentry/components/events/interfaces/debugMeta/debugMetaSearchContext';
import {Message} from 'sentry/components/events/interfaces/message';
import {eventHasSyntheticTrace} from 'sentry/components/events/interfaces/performance/utils';
import {
  ANR_ROOT_CAUSE_ANCHOR_ID,
  isAndroidAnrMechanism,
} from 'sentry/components/events/interfaces/utils';
import {EventRRWebIntegration} from 'sentry/components/events/rrwebIntegration';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {t} from 'sentry/locale';
import type {Entry, EntryMap, Event, EventTransaction} from 'sentry/types/event';
import {EntryType} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {IssueCategory, IssueType} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {defined} from 'sentry/utils/defined';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {isJavascriptPlatform, isMobilePlatform} from 'sentry/utils/platform';
import {getReplayIdFromEvent} from 'sentry/utils/replays/getReplayIdFromEvent';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {LOGS_DRAWER_QUERY_PARAM} from 'sentry/views/explore/logs/constants';
import type {METRICS_DRAWER_QUERY_PARAM} from 'sentry/views/explore/metrics/constants';
import {useInvestigationsEnabled} from 'sentry/views/investigations/utils';
import {SectionKey, useIssueDetails} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';
import {useCopyIssueDetails} from 'sentry/views/issueDetails/hooks/useCopyIssueDetails';

import {LazyEventSection} from './lazyEventSection';

// Only rendered for specific issue types or event data
const LazyEventGpuCrashReport = lazy(() =>
  import('sentry/components/events/gpuCrashReport').then(module => ({
    default: module.EventGpuCrashReport,
  }))
);

const LazyDebugMeta = lazy(() =>
  import('sentry/components/events/interfaces/debugMeta').then(module => ({
    default: module.DebugMeta,
  }))
);

const LazyProguardSection = lazy(() =>
  import('sentry/components/events/interfaces/debugMeta/proguardSection').then(
    module => ({default: module.ProguardSection})
  )
);

const LazyUptimeAssertionsSection = lazy(() =>
  import('sentry/components/events/interfaces/uptime/uptimeAssertionsSection').then(
    module => ({default: module.UptimeAssertionsSection})
  )
);

const LazyMetricIssueSeerInvestigationSection = lazy(() =>
  import('sentry/views/issueDetails/sidebar/metricDetectorTriggeredSection').then(
    module => ({default: module.MetricIssueSeerInvestigationSection})
  )
);

const LazyMetricDetectorTriggeredSection = lazy(() =>
  import('sentry/views/issueDetails/sidebar/metricDetectorTriggeredSection').then(
    module => ({default: module.MetricDetectorTriggeredSection})
  )
);

const LazyEventFunctionBreakpointChart = lazy(() =>
  import('sentry/components/events/eventStatisticalDetector/functionBreakpointChart').then(
    module => ({default: module.EventFunctionBreakpointChart})
  )
);

const LazyEventDifferentialFlamegraph = lazy(() =>
  import('sentry/components/events/eventStatisticalDetector/eventDifferentialFlamegraph').then(
    module => ({default: module.EventDifferentialFlamegraph})
  )
);

const LazySizeAnalysisTriggeredSection = lazy(() =>
  import('sentry/views/issueDetails/sidebar/sizeAnalysisTriggeredSection').then(
    module => ({default: module.SizeAnalysisTriggeredSection})
  )
);

const LazyEventInsightDiff = lazy(() =>
  import('sentry/components/events/eventInsightDiff').then(module => ({
    default: module.EventInsightDiff,
  }))
);

const LazyEventXrayDiff = lazy(() =>
  import('sentry/components/events/eventXrayDiff').then(module => ({
    default: module.EventXrayDiff,
  }))
);

const LazyProfilePreviewSection = lazy(() =>
  import('sentry/views/issueDetails/profilePreviewSection').then(module => ({
    default: module.ProfilePreviewSection,
  }))
);

const LazyEventUserFeedback = lazy(() =>
  import('sentry/components/events/userFeedback').then(module => ({
    default: module.EventUserFeedback,
  }))
);

const LazyLowValueSpanProblemSection = lazy(() =>
  import('sentry/views/issueDetails/configurationIssues/lowValueSpanIssues/lowValueSpanProblemSection').then(
    module => ({default: module.LowValueSpanProblemSection})
  )
);

const LazyLowValueSpanTroubleshootingSection = lazy(() =>
  import('sentry/views/issueDetails/configurationIssues/lowValueSpanIssues/lowValueSpanTroubleshootingSection').then(
    module => ({default: module.LowValueSpanTroubleshootingSection})
  )
);

const LazyEventEvidence = lazy(() =>
  import('sentry/components/events/eventEvidence').then(module => ({
    default: module.EventEvidence,
  }))
);

const LazyAnrRootCauseSection = lazy(() =>
  import('sentry/components/events/interfaces/performance/anrRootCauseSection').then(
    module => ({default: module.AnrRootCauseSection})
  )
);

const LazySpanEvidenceSection = lazy(() =>
  import('sentry/components/events/interfaces/performance/spanEvidence').then(module => ({
    default: module.SpanEvidenceSection,
  }))
);

const LazyCsp = lazy(() =>
  import('sentry/components/events/interfaces/csp').then(module => ({
    default: module.Csp,
  }))
);

const LazyTemplate = lazy(() =>
  import('sentry/components/events/interfaces/template').then(module => ({
    default: module.Template,
  }))
);

// Below the fold for an error event, loaded once scrolled near the viewport
const LazyBreadcrumbsDataSection = lazy(() =>
  import('sentry/components/events/breadcrumbs/breadcrumbsDataSection').then(module => ({
    default: module.BreadcrumbsDataSection,
  }))
);

const LazyOurlogsSection = lazy(() =>
  import('sentry/components/events/ourlogs/ourlogsSection').then(module => ({
    default: module.OurlogsSection,
  }))
);

const LazyMetricsSection = lazy(() =>
  import('sentry/components/events/metrics/metricsSection').then(module => ({
    default: module.MetricsSection,
  }))
);

const LazyEventTraceView = lazy(() =>
  import('sentry/components/events/interfaces/performance/eventTraceView').then(
    module => ({default: module.EventTraceView})
  )
);

const LazyRequest = lazy(() =>
  import('sentry/components/events/interfaces/request').then(module => ({
    default: module.Request,
  }))
);

const LazyEventTagsDataSection = lazy(() =>
  import('sentry/components/events/eventTagsAndScreenshot/tags').then(module => ({
    default: module.EventTagsDataSection,
  }))
);

const LazyEventContexts = lazy(() =>
  import('sentry/components/events/contexts').then(module => ({
    default: module.EventContexts,
  }))
);

const LazyEventFeatureFlagSection = lazy(() =>
  import('sentry/components/events/featureFlags/eventFeatureFlagSection').then(
    module => ({default: module.EventFeatureFlagSection})
  )
);

const LazyEventExtraData = lazy(() =>
  import('sentry/components/events/eventExtraData').then(module => ({
    default: module.EventExtraData,
  }))
);

const LazyEventPackageData = lazy(() =>
  import('sentry/components/events/packageData').then(module => ({
    default: module.EventPackageData,
  }))
);

const LazyEventAttachments = lazy(() =>
  import('sentry/components/events/eventAttachments').then(module => ({
    default: module.EventAttachments,
  }))
);

const LazyEventSdk = lazy(() =>
  import('sentry/components/events/eventSdk').then(module => ({default: module.EventSdk}))
);

const LazyEventGroupingInfoSection = lazy(() =>
  import('sentry/components/events/groupingInfo/groupingInfoSection').then(module => ({
    default: module.EventGroupingInfoSection,
  }))
);

// Typed against the real params so a rename fails typecheck, without pulling
// the explore constants into this chunk.
const LOGS_DRAWER_PARAM: typeof LOGS_DRAWER_QUERY_PARAM = 'logsDrawer';
const METRICS_DRAWER_PARAM: typeof METRICS_DRAWER_QUERY_PARAM = 'metricsDrawer';

export interface EventDetailsContentProps {
  group: Group;
  project: Project;
  event?: Event;
}

export function EventDetailsContent({
  group,
  event,
  project,
}: Required<Pick<EventDetailsContentProps, 'group' | 'event' | 'project'>>) {
  const organization = useOrganization();
  const location = useLocation();
  const {navScrollMargin} = useIssueDetails();
  const investigationsEnabled = useInvestigationsEnabled();
  const tagsRef = useRef<HTMLDivElement>(null);
  const eventEntries = useMemo(() => {
    const {entries} = event;
    return entries.reduce<Partial<EntryMap>>((entryMap, entry) => {
      (entryMap as Record<string, Entry>)[entry.type] = entry;
      return entryMap;
    }, {});
  }, [event]);

  const projectSlug = project.slug;
  const hasReplay = Boolean(getReplayIdFromEvent(event));
  const mechanism = event.tags?.find(({key}) => key === 'mechanism')?.value;
  const isANR = isAndroidAnrMechanism(mechanism);

  useCopyIssueDetails(group, event);

  const issueTypeConfig = getConfigForIssueType(group, group.project);

  const traceId = event.contexts.trace?.trace_id;
  // The deferred sections below decide for themselves whether to render. These
  // repeat the cheap part of those checks so a section that will show keeps its
  // anchor and Jump To entry before its chunk loads.
  const hasTracePreview =
    issueTypeConfig.trace.enabled &&
    !!traceId &&
    !eventHasSyntheticTrace(event) &&
    !issueTypeConfig.spanEvidence.enabled;
  const hasBreadcrumbs =
    (eventEntries[EntryType.BREADCRUMBS]?.data?.values?.length ?? 0) > 0;
  const hasContexts = useMemo(() => getOrderedContextItems(event).length > 0, [event]);
  const hasFeatureFlagSection =
    group.issueCategory === IssueCategory.ERROR &&
    (project.hasFlags ||
      (event.contexts?.flags?.values ?? []).some(
        flag => typeof flag?.flag === 'string' && typeof flag.result === 'boolean'
      ));

  return (
    <DebugMetaSearchProvider key={event.id}>
      <ErrorBoundary mini>
        <HighlightsIconSummary event={event} group={group} />
      </ErrorBoundary>
      {issueTypeConfig.tags.enabled && (
        <HighlightsDataSection event={event} project={project} />
      )}
      {isMobilePlatform(project.platform) && event.contexts?.profile?.profiler_id && (
        <LazyLoad
          LazyComponent={LazyProfilePreviewSection}
          event={event}
          project={project}
          loadingFallback={null}
        />
      )}
      {event.userReport && (
        <FoldSection title={t('User Feedback')} sectionKey={SectionKey.USER_FEEDBACK}>
          <LazyLoad LazyComponent={LazyEventUserFeedback} report={event.userReport} />
        </FoldSection>
      )}
      {issueTypeConfig.configurationProblem.enabled && (
        <FoldSection sectionKey={SectionKey.CONFIGURATION_PROBLEM} title={t('Problem')}>
          {/* Low-value spans is the only consumer of configurationProblem today;
              the implementation will be generalized once more configuration
              issues opt into this flag. */}
          <LazyLoad LazyComponent={LazyLowValueSpanProblemSection} event={event} />
        </FoldSection>
      )}
      {issueTypeConfig.configurationTroubleshooting.enabled && (
        <FoldSection
          sectionKey={SectionKey.CONFIGURATION_TROUBLESHOOTING}
          title={t('Troubleshooting')}
        >
          {/* Low-value spans is the only consumer of configurationTroubleshooting
              today; the implementation will be generalized once more
              configuration issues opt into this flag. */}
          <LazyLoad
            LazyComponent={LazyLowValueSpanTroubleshootingSection}
            event={event}
            project={project}
          />
        </FoldSection>
      )}
      {event.occurrence && (
        <LazyLoad
          LazyComponent={LazyEventEvidence}
          event={event}
          group={group}
          project={project}
          loadingFallback={null}
        />
      )}
      {group.issueType === IssueType.UPTIME_DOMAIN_FAILURE && (
        <LazyLoad
          LazyComponent={LazyUptimeAssertionsSection}
          event={event}
          loadingFallback={null}
        />
      )}
      {group.issueType === IssueType.METRIC_ISSUE && investigationsEnabled && (
        <LazyLoad
          LazyComponent={LazyMetricIssueSeerInvestigationSection}
          group={group}
          event={event}
          loadingFallback={null}
        />
      )}
      {defined(eventEntries[EntryType.MESSAGE]) && (
        <EntryErrorBoundary type={EntryType.MESSAGE}>
          <Message event={event} data={eventEntries[EntryType.MESSAGE].data} />
        </EntryErrorBoundary>
      )}
      {event.contexts.gpu_crash && (
        <ErrorBoundary mini>
          <LazyLoad
            LazyComponent={LazyEventGpuCrashReport}
            event={event}
            loadingFallback={null}
          />
        </ErrorBoundary>
      )}
      <EventStackTrace event={event} group={group} projectSlug={projectSlug} />
      <ScreenshotDataSection event={event} projectSlug={project.slug} />
      {isANR && (
        // The anchor lets the stack trace's suspect frame tag scroll here before
        // the section has loaded, which is also what brings it into view.
        <div id={ANR_ROOT_CAUSE_ANCHOR_ID} style={{scrollMarginTop: navScrollMargin}}>
          <LazyEventSection>
            <LazyAnrRootCauseSection event={event} organization={organization} />
          </LazyEventSection>
        </div>
      )}
      {issueTypeConfig.spanEvidence.enabled && (
        <LazyLoad
          LazyComponent={LazySpanEvidenceSection}
          event={event as EventTransaction}
          organization={organization}
          projectSlug={project.slug}
          loadingFallback={null}
        />
      )}
      {issueTypeConfig.regression.enabled && (
        <ErrorBoundary mini>
          <EventRegressionSummary event={event} group={group} />
        </ErrorBoundary>
      )}
      {issueTypeConfig.profilingDurationRegression.enabled && (
        <Fragment>
          <ErrorBoundary mini>
            <LazyLoad
              LazyComponent={LazyEventFunctionBreakpointChart}
              event={event}
              group={group}
            />
          </ErrorBoundary>
          <ErrorBoundary mini>
            <FoldSection
              sectionKey={SectionKey.REGRESSION_FLAMEGRAPH}
              title={t('Regression Flamegraph')}
            >
              <b>{t('Largest Changes in Call Stack Frequency')}</b>
              <p>
                {t(`See which functions changed the most before and after the regression. The
            frame with the largest increase in call stack population likely
            contributed to the cause for the duration regression.`)}
              </p>
              <LazyLoad
                LazyComponent={LazyEventDifferentialFlamegraph}
                event={event}
                group={group}
              />
            </FoldSection>
          </ErrorBoundary>
        </Fragment>
      )}
      {group.issueType === IssueType.METRIC_ISSUE && (
        <ErrorBoundary customComponent={() => null}>
          <LazyLoad
            LazyComponent={LazyMetricDetectorTriggeredSection}
            group={group}
            event={event}
            loadingFallback={null}
          />
        </ErrorBoundary>
      )}
      {group.issueCategory === IssueCategory.PREPROD && (
        <ErrorBoundary customComponent={() => null}>
          <LazyLoad
            LazyComponent={LazySizeAnalysisTriggeredSection}
            event={event}
            loadingFallback={null}
          />
        </ErrorBoundary>
      )}
      <EventHydrationDiff event={event} group={group} />
      <EventReplay event={event} group={group} projectSlug={project.slug} />
      {defined(eventEntries[EntryType.CSP]) && (
        <EntryErrorBoundary type={EntryType.CSP}>
          <LazyLoad
            LazyComponent={LazyCsp}
            event={event}
            data={eventEntries[EntryType.CSP].data}
            loadingFallback={null}
          />
        </EntryErrorBoundary>
      )}
      {defined(eventEntries[EntryType.TEMPLATE]) && (
        <EntryErrorBoundary type={EntryType.TEMPLATE}>
          <LazyLoad
            LazyComponent={LazyTemplate}
            event={event}
            data={eventEntries[EntryType.TEMPLATE].data}
            loadingFallback={null}
          />
        </EntryErrorBoundary>
      )}
      {hasBreadcrumbs && (
        <LazyEventSection placeholderSectionKey={SectionKey.BREADCRUMBS}>
          <LazyBreadcrumbsDataSection event={event} />
        </LazyEventSection>
      )}
      {(traceId || hasReplay) && (
        <ErrorBoundary mini message={t('There was a problem loading logs.')}>
          <Feature features="ourlogs-enabled" organization={organization}>
            <LazyEventSection
              forceRender={LOGS_DRAWER_PARAM in location.query}
              ownErrorBoundary={false}
            >
              <LazyOurlogsSection event={event} group={group} />
            </LazyEventSection>
          </Feature>
        </ErrorBoundary>
      )}
      {traceId && (
        <ErrorBoundary mini message={t('There was a problem loading metrics.')}>
          <Feature features="tracemetrics-enabled" organization={organization}>
            <LazyEventSection
              forceRender={METRICS_DRAWER_PARAM in location.query}
              ownErrorBoundary={false}
            >
              <LazyMetricsSection event={event} />
            </LazyEventSection>
          </Feature>
        </ErrorBoundary>
      )}
      {hasTracePreview && (
        <LazyEventSection placeholderSectionKey={SectionKey.TRACE}>
          <LazyEventTraceView group={group} event={event} organization={organization} />
        </LazyEventSection>
      )}
      {defined(eventEntries[EntryType.REQUEST]) && (
        <EntryErrorBoundary type={EntryType.REQUEST}>
          <LazyEventSection ownErrorBoundary={false}>
            <LazyRequest event={event} data={eventEntries[EntryType.REQUEST].data} />
          </LazyEventSection>
        </EntryErrorBoundary>
      )}
      {issueTypeConfig.tags.enabled ? (
        <LazyEventSection placeholderSectionKey={SectionKey.TAGS}>
          <LazyEventTagsDataSection
            event={event}
            projectSlug={project.slug}
            ref={tagsRef}
          />
        </LazyEventSection>
      ) : null}
      {issueTypeConfig.contexts.enabled && hasContexts && (
        <LazyEventSection placeholderSectionKey={SectionKey.CONTEXTS}>
          <LazyEventContexts event={event} />
        </LazyEventSection>
      )}
      {hasFeatureFlagSection && (
        <ErrorBoundary mini message={t('There was a problem loading feature flags.')}>
          <LazyEventSection
            placeholderSectionKey={SectionKey.FEATURE_FLAGS}
            ownErrorBoundary={false}
          >
            <LazyEventFeatureFlagSection group={group} project={project} event={event} />
          </LazyEventSection>
        </ErrorBoundary>
      )}
      <LazyEventSection>
        <LazyEventExtraData event={event} />
      </LazyEventSection>
      <EventFlamegraph event={event} project={project} />
      <EventViewHierarchy event={event} project={project} />
      {group.issueCategory === IssueCategory.PREPROD && (
        <Fragment>
          <LazyLoad
            LazyComponent={LazyEventInsightDiff}
            event={event}
            project={project}
            loadingFallback={null}
          />
          <LazyLoad
            LazyComponent={LazyEventXrayDiff}
            event={event}
            project={project}
            loadingFallback={null}
          />
        </Fragment>
      )}
      <LazyEventSection>
        <LazyEventPackageData event={event} />
      </LazyEventSection>
      <LazyEventSection>
        <LazyEventAttachments event={event} project={project} group={group} />
      </LazyEventSection>
      <LazyEventSection>
        <LazyEventSdk sdk={event.sdk} meta={event._meta?.sdk} />
      </LazyEventSection>
      <EventProcessingErrors event={event} project={project} isShare={false} />
      {defined(eventEntries[EntryType.DEBUGMETA]) &&
        !isJavascriptPlatform(event.platform) && (
          <EntryErrorBoundary type={EntryType.DEBUGMETA}>
            <LazyLoad
              LazyComponent={LazyDebugMeta}
              event={event}
              projectSlug={projectSlug}
              groupId={group?.id}
              data={eventEntries[EntryType.DEBUGMETA].data}
              loadingFallback={null}
            />
            <LazyLoad
              LazyComponent={LazyProguardSection}
              data={eventEntries[EntryType.DEBUGMETA].data}
              projectSlug={projectSlug}
              loadingFallback={null}
            />
          </EntryErrorBoundary>
        )}
      {event.groupID && issueTypeConfig.groupingInfo.enabled && (
        <LazyEventSection>
          <LazyEventGroupingInfoSection
            projectSlug={project.slug}
            event={event}
            showGroupingConfig={
              organization.features.includes('set-grouping-config') &&
              'groupingConfig' in event
            }
            group={group}
          />
        </LazyEventSection>
      )}
      {!hasReplay && (
        <EventRRWebIntegration
          event={event}
          orgId={organization.slug}
          projectSlug={project.slug}
        />
      )}
    </DebugMetaSearchProvider>
  );
}
