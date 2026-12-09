import {agentMonitoringEventMap} from './agentMonitoringAnalyticsEvents';
import {alertsEventMap} from './alertsAnalyticsEvents';
import {authV2EventMap} from './authV2AnalyticsEvents';
import {breadcrumbsAnalyticsEventMap} from './breadcrumbsAnalyticsEvents';
import {commandPaletteEventMap} from './commandPaletteAnalyticsEvents';
import {conversationsEventMap} from './conversationsAnalyticsEvents';
import {coreUIEventMap} from './coreuiAnalyticsEvents';
import {dashboardsEventMap} from './dashboardsAnalyticsEvents';
import {discoverEventMap} from './discoverAnalyticsEvents';
import {dynamicSamplingEventMap} from './dynamicSamplingAnalyticsEvents';
import {ecosystemEventMap} from './ecosystemAnalyticsEvents';
import {exploreAnalyticsEventMap} from './exploreAnalyticsEvents';
import {featureFlagEventMap} from './featureFlagAnalyticsEvents';
import {feedbackEventMap} from './feedbackAnalyticsEvents';
import {gamingEventMap} from './gamingAnalyticsEvents';
import {growthEventMap} from './growthAnalyticsEvents';
import {insightEventMap} from './insightAnalyticEvents';
import {integrationEventMap} from './integrations';
import {issueEventMap} from './issueAnalyticsEvents';
import {laravelInsightsEventMap} from './laravelInsightsAnalyticsEvents';
import {logsAnalyticsEventMap} from './logsAnalyticsEvent';
import {mcpMonitoringEventMap} from './mcpMonitoringAnalyticsEvents';
import {metricsAnalyticsEventMap} from './metricsAnalyticsEvent';
import {monitorsEventMap} from './monitorsAnalyticsEvents';
import {navigationAnalyticsEventMap} from './navigationAnalyticsEvents';
import {nextJsInsightsEventMap} from './nextJsInsightsAnalyticsEvents';
import {onboardingEventMap} from './onboardingAnalyticsEvents';
import {performanceEventMap} from './performanceAnalyticsEvents';
import {preprodBuildEventMap} from './preprodBuildAnalyticsEvents';
import {productEmptyStateEventMap} from './productEmptyStateAnalyticsEvents';
import {profilingEventMap} from './profilingAnalyticsEvents';
import {projectCreationEventMap} from './projectCreationAnalyticsEvents';
import {quickStartEventMap} from './quickStartAnalyticsEvents';
import {releasesEventMap} from './releasesAnalyticsEvents';
import {replayEventMap} from './replayAnalyticsEvents';
import {searchEventMap} from './searchAnalyticsEvents';
import {seerAnalyticsEventsMap} from './seerAnalyticsEvents';
import {settingsEventMap} from './settingsAnalyticsEvents';
import {signupEventMap} from './signupAnalyticsEvents';
import {stackTraceEventMap} from './stackTraceAnalyticsEvents';
import {statsEventMap} from './statsAnalyticsEvents';
import {tempestEventMap} from './tempestAnalyticsEvents';
import {tracingEventMap} from './tracingEventMap';
import {workflowEventMap} from './workflowAnalyticsEvents';

/**
 * Event key to Amplitude event name for every analytics event defined in
 * Sentry. Only `sentry/utils/analytics` should import this, lazily.
 */
export const allEventMap: Record<string, string | null> = {
  ...commandPaletteEventMap,
  ...authV2EventMap,
  ...agentMonitoringEventMap,
  ...alertsEventMap,
  ...conversationsEventMap,
  ...breadcrumbsAnalyticsEventMap,
  ...coreUIEventMap,
  ...dashboardsEventMap,
  ...discoverEventMap,
  ...featureFlagEventMap,
  ...feedbackEventMap,
  ...growthEventMap,
  ...insightEventMap,
  ...issueEventMap,
  ...laravelInsightsEventMap,
  ...monitorsEventMap,
  ...nextJsInsightsEventMap,
  ...performanceEventMap,
  ...preprodBuildEventMap,
  ...tracingEventMap,
  ...profilingEventMap,
  ...exploreAnalyticsEventMap,
  ...logsAnalyticsEventMap,
  ...metricsAnalyticsEventMap,
  ...releasesEventMap,
  ...replayEventMap,
  ...searchEventMap,
  ...seerAnalyticsEventsMap,
  ...settingsEventMap,
  ...workflowEventMap,
  ...dynamicSamplingEventMap,
  ...onboardingEventMap,
  ...gamingEventMap,
  ...stackTraceEventMap,
  ...ecosystemEventMap,
  ...integrationEventMap,
  ...productEmptyStateEventMap,
  ...projectCreationEventMap,
  ...signupEventMap,
  ...statsEventMap,
  ...quickStartEventMap,
  ...navigationAnalyticsEventMap,
  ...tempestEventMap,
  ...mcpMonitoringEventMap,
};
