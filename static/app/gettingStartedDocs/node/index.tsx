import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {replayOnboardingJsLoader} from 'sentry/gettingStartedDocs/javascript/jsLoader';

import {agentMonitoring} from './agentMonitoring';
import {crashReport} from './crashReport';
import {featureFlag} from './featureFlag';
import {getNodeFeedbackOnboarding} from './feedback';
import {logs} from './logs';
import {mcp} from './mcp';
import {getNodeMetricsOnboarding} from './metrics';
import {onboarding} from './onboarding';
import {performance} from './performance';
import {profiling} from './profiling';

export const docs: Docs = {
  onboarding,
  replayOnboardingJsLoader,
  performanceOnboarding: performance,
  crashReportOnboarding: crashReport,
  feedbackOnboardingCrashApi: getNodeFeedbackOnboarding(),
  profilingOnboarding: profiling,
  featureFlagOnboarding: featureFlag(),
  logsOnboarding: logs,
  metricsOnboarding: getNodeMetricsOnboarding({
    docsPlatform: 'node',
    packageName: '@sentry/node',
  }),
  agentMonitoringOnboarding: agentMonitoring(),
  mcpOnboarding: mcp,
};
