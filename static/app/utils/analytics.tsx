import type {AgentMonitoringEventParameters} from './analytics/agentMonitoringAnalyticsEvents';
import type {AlertsEventParameters} from './analytics/alertsAnalyticsEvents';
import type {AuthV2EventParameters} from './analytics/authV2AnalyticsEvents';
import type {BreadcrumbsAnalyticsEventParameters} from './analytics/breadcrumbsAnalyticsEvents';
import type {CommandPaletteEventParameters} from './analytics/commandPaletteAnalyticsEvents';
import type {ConversationsEventParameters} from './analytics/conversationsAnalyticsEvents';
import type {CoreUIEventParameters} from './analytics/coreuiAnalyticsEvents';
import type {DashboardsEventParameters} from './analytics/dashboardsAnalyticsEvents';
import type {DiscoverEventParameters} from './analytics/discoverAnalyticsEvents';
import type {DynamicSamplingEventParameters} from './analytics/dynamicSamplingAnalyticsEvents';
import type {EcosystemEventParameters} from './analytics/ecosystemAnalyticsEvents';
import type {ExploreAnalyticsEventParameters} from './analytics/exploreAnalyticsEvents';
import type {FeatureFlagEventParameters} from './analytics/featureFlagAnalyticsEvents';
import type {FeedbackEventParameters} from './analytics/feedbackAnalyticsEvents';
import type {GamingAnalyticsEventParameters} from './analytics/gamingAnalyticsEvents';
import type {GrowthEventParameters} from './analytics/growthAnalyticsEvents';
import type {InsightEventParameters} from './analytics/insightAnalyticEvents';
import type {IntegrationEventParameters} from './analytics/integrations';
import type {IssueEventParameters} from './analytics/issueAnalyticsEvents';
import type {LaravelInsightsEventParameters} from './analytics/laravelInsightsAnalyticsEvents';
import type {LogsAnalyticsEventParameters} from './analytics/logsAnalyticsEvent';
import {
  makeAnalyticsFunction,
  trackAnalyticsWithPendingEventName,
} from './analytics/makeAnalyticsFunction';
import type {McpMonitoringEventParameters} from './analytics/mcpMonitoringAnalyticsEvents';
import type {MetricsAnalyticsEventParameters} from './analytics/metricsAnalyticsEvent';
import type {MonitorsEventParameters} from './analytics/monitorsAnalyticsEvents';
import type {OnboardingEventParameters} from './analytics/onboardingAnalyticsEvents';
import type {PerformanceEventParameters} from './analytics/performanceAnalyticsEvents';
import type {PreprodBuildEventParameters} from './analytics/preprodBuildAnalyticsEvents';
import type {ProductEmptyStateEventParameters} from './analytics/productEmptyStateAnalyticsEvents';
import type {ProfilingEventParameters} from './analytics/profilingAnalyticsEvents';
import type {ProjectCreationEventParameters} from './analytics/projectCreationAnalyticsEvents';
import type {QuickStartEventParameters} from './analytics/quickStartAnalyticsEvents';
import type {ReleasesEventParameters} from './analytics/releasesAnalyticsEvents';
import type {ReplayEventParameters} from './analytics/replayAnalyticsEvents';
import type {SearchEventParameters} from './analytics/searchAnalyticsEvents';
import type {SeerAnalyticsEventsParameters} from './analytics/seerAnalyticsEvents';
import type {SettingsEventParameters} from './analytics/settingsAnalyticsEvents';
import type {SignupAnalyticsParameters} from './analytics/signupAnalyticsEvents';
import type {StackTraceEventParameters} from './analytics/stackTraceAnalyticsEvents';
import type {StatsEventParameters} from './analytics/statsAnalyticsEvents';
import type {TempestEventParameters} from './analytics/tempestAnalyticsEvents';
import type {TracingEventParameters} from './analytics/tracingEventMap';
import type {TeamInsightsEventParameters} from './analytics/workflowAnalyticsEvents';

interface EventParameters
  extends
    CommandPaletteEventParameters,
    AuthV2EventParameters,
    GrowthEventParameters,
    AgentMonitoringEventParameters,
    AlertsEventParameters,
    ConversationsEventParameters,
    BreadcrumbsAnalyticsEventParameters,
    CoreUIEventParameters,
    DashboardsEventParameters,
    DiscoverEventParameters,
    FeatureFlagEventParameters,
    FeedbackEventParameters,
    InsightEventParameters,
    IssueEventParameters,
    LaravelInsightsEventParameters,
    McpMonitoringEventParameters,
    MonitorsEventParameters,
    PerformanceEventParameters,
    ProfilingEventParameters,
    PreprodBuildEventParameters,
    ReleasesEventParameters,
    ReplayEventParameters,
    SearchEventParameters,
    SeerAnalyticsEventsParameters,
    SettingsEventParameters,
    TeamInsightsEventParameters,
    DynamicSamplingEventParameters,
    OnboardingEventParameters,
    GamingAnalyticsEventParameters,
    StackTraceEventParameters,
    EcosystemEventParameters,
    IntegrationEventParameters,
    ProductEmptyStateEventParameters,
    ProjectCreationEventParameters,
    SignupAnalyticsParameters,
    LogsAnalyticsEventParameters,
    MetricsAnalyticsEventParameters,
    TracingEventParameters,
    StatsEventParameters,
    ExploreAnalyticsEventParameters,
    QuickStartEventParameters,
    TempestEventParameters,
    Record<string, Record<string, any>> {}

/**
 * Analytics and metric tracking functionality.
 *
 * These are primarily driven through hooks provided through the hook registry. For
 * sentry.io these are currently mapped to our in-house analytics backend
 * 'Reload' and the Amplitude service.
 *
 * NOTE: sentry.io contributors, you will need to ensure that the eventKey
 *       passed exists as an event key in the Reload events.py configuration:
 *
 *       https://github.com/getsentry/reload/blob/master/reload_app/events.py
 *
 * NOTE: sentry.io contributors, if you are using `gauge` or `increment` the
 *       name must be added to the Reload metrics module:
 *
 *       https://github.com/getsentry/reload/blob/master/reload_app/metrics/__init__.py
 */

type TrackAnalytics = ReturnType<typeof makeAnalyticsFunction<EventParameters>>;
type EventNames = Record<string, string | null>;

let dispatch: TrackAnalytics | undefined;
let eventNames: Promise<EventNames> | undefined;

/**
 * This should be used with all analytics events regardless of the analytics
 * destination which includes Reload, Amplitude, and Google Analytics. All
 * events go to Reload. If eventName is defined, events also go to Amplitude.
 * For more details, refer to makeAnalyticsFunction.
 *
 * Should be used for all analytics that are defined in Sentry.
 */
export const trackAnalytics: TrackAnalytics = (eventKey, analyticsParams, options) => {
  if (dispatch) {
    dispatch(eventKey, analyticsParams, options);
    return;
  }

  // The event is handed over now, so it is recorded with the page as it is.
  // Only the part that needs the event name waits for the names to load.
  trackAnalyticsWithPendingEventName(
    eventKey,
    loadEventNames().then(names => names[eventKey] ?? null),
    analyticsParams,
    {...options, time: options?.time ?? Date.now()}
  );
};

/**
 * Fetches the event key to event name maps on the first interaction. The maps
 * are large and Amplitude does not load before the user does something either.
 */
function loadEventNames(): Promise<EventNames> {
  eventNames ??= waitForInteraction()
    .then(() => import('./analytics/allEventMap'))
    .then(
      ({allEventMap}) => {
        dispatch = makeAnalyticsFunction<EventParameters>(allEventMap);
        return allEventMap;
      },
      () => {
        // The chunk failed to load, fetch it again on the next interaction so
        // the events waiting for it are still sent
        eventNames = undefined;
        return loadEventNames();
      }
    );

  return eventNames;
}

/**
 * Resolves the first time the user interacts with the page, or when the page
 * is hidden or left, so waiting events still get a chance to be sent.
 */
function waitForInteraction(): Promise<void> {
  return new Promise(resolve => {
    const controller = new AbortController();
    const listenerOptions = {capture: true, passive: true, signal: controller.signal};
    const done = () => {
      controller.abort();
      resolve();
    };

    window.addEventListener('pointerdown', done, listenerOptions);
    window.addEventListener('keydown', done, listenerOptions);
    window.addEventListener('wheel', done, listenerOptions);
    window.addEventListener('pagehide', done, listenerOptions);
    document.addEventListener(
      'visibilitychange',
      () => {
        if (document.visibilityState === 'hidden') {
          done();
        }
      },
      listenerOptions
    );
  });
}

// JSDOM implements window.performance but not window.performance.mark
export const CAN_MARK =
  window.performance &&
  typeof window.performance.mark === 'function' &&
  typeof window.performance.measure === 'function' &&
  typeof window.performance.getEntriesByName === 'function' &&
  typeof window.performance.clearMeasures === 'function';
