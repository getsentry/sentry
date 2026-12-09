import {Fragment, lazy, useMemo, useRef} from 'react';

import {Feature} from 'sentry/components/acl/feature';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {BreadcrumbsDataSection} from 'sentry/components/events/breadcrumbs/breadcrumbsDataSection';
import {EventContexts} from 'sentry/components/events/contexts';
import {EntryErrorBoundary} from 'sentry/components/events/entryErrorBoundary';
import {EventAttachments} from 'sentry/components/events/eventAttachments';
import {EventEvidence} from 'sentry/components/events/eventEvidence';
import {EventExtraData} from 'sentry/components/events/eventExtraData';
import {EventFlamegraph} from 'sentry/components/events/eventFlamegraph';
import {EventHydrationDiff} from 'sentry/components/events/eventHydrationDiff';
import {EventProcessingErrors} from 'sentry/components/events/eventProcessingErrors';
import {EventReplay} from 'sentry/components/events/eventReplay';
import {EventSdk} from 'sentry/components/events/eventSdk';
import {EventStackTrace} from 'sentry/components/events/eventStackTrace';
import {EventRegressionSummary} from 'sentry/components/events/eventStatisticalDetector/eventRegressionSummary';
import {ScreenshotDataSection} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/screenshotDataSection';
import {EventTagsDataSection} from 'sentry/components/events/eventTagsAndScreenshot/tags';
import {EventViewHierarchy} from 'sentry/components/events/eventViewHierarchy';
import {EventFeatureFlagSection} from 'sentry/components/events/featureFlags/eventFeatureFlagSection';
import {EventGroupingInfoSection} from 'sentry/components/events/groupingInfo/groupingInfoSection';
import {HighlightsDataSection} from 'sentry/components/events/highlights/highlightsDataSection';
import {HighlightsIconSummary} from 'sentry/components/events/highlights/highlightsIconSummary';
import {Csp} from 'sentry/components/events/interfaces/csp';
import {DebugMetaSearchProvider} from 'sentry/components/events/interfaces/debugMeta/debugMetaSearchContext';
import {Message} from 'sentry/components/events/interfaces/message';
import {AnrRootCause} from 'sentry/components/events/interfaces/performance/anrRootCause';
import {EventTraceView} from 'sentry/components/events/interfaces/performance/eventTraceView';
import {SpanEvidenceSection} from 'sentry/components/events/interfaces/performance/spanEvidence';
import {TRACE_WATERFALL_PREFERENCES_KEY} from 'sentry/components/events/interfaces/performance/utils';
import {Request} from 'sentry/components/events/interfaces/request';
import {Template} from 'sentry/components/events/interfaces/template';
import {isAndroidAnrMechanism} from 'sentry/components/events/interfaces/utils';
import {MetricsSection} from 'sentry/components/events/metrics/metricsSection';
import {OurlogsSection} from 'sentry/components/events/ourlogs/ourlogsSection';
import {EventPackageData} from 'sentry/components/events/packageData';
import {EventRRWebIntegration} from 'sentry/components/events/rrwebIntegration';
import {EventUserFeedback} from 'sentry/components/events/userFeedback';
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
import {useOrganization} from 'sentry/utils/useOrganization';
import {useInvestigationsEnabled} from 'sentry/views/investigations/utils';
import {LowValueSpanProblemSection} from 'sentry/views/issueDetails/configurationIssues/lowValueSpanIssues/lowValueSpanProblemSection';
import {LowValueSpanTroubleshootingSection} from 'sentry/views/issueDetails/configurationIssues/lowValueSpanIssues/lowValueSpanTroubleshootingSection';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {FoldSection} from 'sentry/views/issueDetails/foldSection';
import {useCopyIssueDetails} from 'sentry/views/issueDetails/hooks/useCopyIssueDetails';
import {
  MetricKitHangFlamegraphBanner,
  shouldShowMetricKitHangFlamegraphBanner,
} from 'sentry/views/issueDetails/metricKitHangFlamegraphBanner';
import {ProfilePreviewSection} from 'sentry/views/issueDetails/profilePreviewSection';
import {DEFAULT_TRACE_VIEW_PREFERENCES} from 'sentry/views/performance/traceDetails/traceState/tracePreferences';
import {TraceStateProvider} from 'sentry/views/performance/traceDetails/traceState/traceStateProvider';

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

  return (
    <DebugMetaSearchProvider key={event.id}>
      <ErrorBoundary mini>
        <HighlightsIconSummary event={event} group={group} />
      </ErrorBoundary>
      {issueTypeConfig.tags.enabled && (
        <HighlightsDataSection event={event} project={project} />
      )}
      {isMobilePlatform(project.platform) && (
        <ProfilePreviewSection event={event} project={project} />
      )}
      {event.userReport && (
        <FoldSection title={t('User Feedback')} sectionKey={SectionKey.USER_FEEDBACK}>
          <EventUserFeedback report={event.userReport} />
        </FoldSection>
      )}
      {issueTypeConfig.configurationProblem.enabled && (
        <FoldSection sectionKey={SectionKey.CONFIGURATION_PROBLEM} title={t('Problem')}>
          {/* Low-value spans is the only consumer of configurationProblem today;
              the implementation will be generalized once more configuration
              issues opt into this flag. */}
          <LowValueSpanProblemSection event={event} />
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
          <LowValueSpanTroubleshootingSection event={event} project={project} />
        </FoldSection>
      )}
      <EventEvidence event={event} group={group} project={project} />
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
      {shouldShowMetricKitHangFlamegraphBanner(event, organization) && (
        <ErrorBoundary mini>
          <MetricKitHangFlamegraphBanner projectId={project.id} />
        </ErrorBoundary>
      )}
      <EventStackTrace event={event} group={group} projectSlug={projectSlug} />
      <ScreenshotDataSection event={event} projectSlug={project.slug} />
      {isANR && (
        <TraceStateProvider
          initialPreferences={DEFAULT_TRACE_VIEW_PREFERENCES}
          preferencesStorageKey={TRACE_WATERFALL_PREFERENCES_KEY}
        >
          <AnrRootCause event={event} organization={organization} />
        </TraceStateProvider>
      )}
      {issueTypeConfig.spanEvidence.enabled && (
        <SpanEvidenceSection
          event={event as EventTransaction}
          organization={organization}
          projectSlug={project.slug}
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
          <Csp event={event} data={eventEntries[EntryType.CSP].data} />
        </EntryErrorBoundary>
      )}
      {defined(eventEntries[EntryType.TEMPLATE]) && (
        <EntryErrorBoundary type={EntryType.TEMPLATE}>
          <Template event={event} data={eventEntries[EntryType.TEMPLATE].data} />
        </EntryErrorBoundary>
      )}
      <BreadcrumbsDataSection event={event} />
      <ErrorBoundary mini message={t('There was a problem loading logs.')}>
        <Feature features="ourlogs-enabled" organization={organization}>
          <OurlogsSection event={event} group={group} />
        </Feature>
      </ErrorBoundary>
      <ErrorBoundary mini message={t('There was a problem loading metrics.')}>
        <Feature features="tracemetrics-enabled" organization={organization}>
          <MetricsSection event={event} />
        </Feature>
      </ErrorBoundary>
      {issueTypeConfig.trace.enabled && event.contexts.trace?.trace_id && (
        <EventTraceView group={group} event={event} organization={organization} />
      )}
      {defined(eventEntries[EntryType.REQUEST]) && (
        <EntryErrorBoundary type={EntryType.REQUEST}>
          <Request event={event} data={eventEntries[EntryType.REQUEST].data} />
        </EntryErrorBoundary>
      )}
      {issueTypeConfig.tags.enabled ? (
        <Fragment>
          <EventTagsDataSection event={event} projectSlug={project.slug} ref={tagsRef} />
        </Fragment>
      ) : null}
      {issueTypeConfig.contexts.enabled && <EventContexts event={event} />}
      <ErrorBoundary mini message={t('There was a problem loading feature flags.')}>
        <EventFeatureFlagSection group={group} project={project} event={event} />
      </ErrorBoundary>
      <EventExtraData event={event} />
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
      <EventPackageData event={event} />
      <EventAttachments event={event} project={project} group={group} />
      <EventSdk sdk={event.sdk} meta={event._meta?.sdk} />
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
        <EventGroupingInfoSection
          projectSlug={project.slug}
          event={event}
          showGroupingConfig={
            organization.features.includes('set-grouping-config') &&
            'groupingConfig' in event
          }
          group={group}
        />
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
