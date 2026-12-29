import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {replayOnboardingJsLoader} from 'sentry/gettingStartedDocs/javascript/jsLoader';
import {agentMonitoring} from 'sentry/gettingStartedDocs/node/agentMonitoring';
import {featureFlag} from 'sentry/gettingStartedDocs/node/featureFlag';
import {getNodeFeedbackOnboarding} from 'sentry/gettingStartedDocs/node/feedback';

import {crashReport} from './crashReport';
import {logs} from './logs';
import {mcp} from './mcp';
import {metrics} from './metrics';
import {onboarding} from './onboarding';
import {profiling} from './profiling';

export const docs: Docs = {
  onboarding,
  replayOnboardingJsLoader,
  crashReportOnboarding: crashReport,
  feedbackOnboardingCrashApi: getNodeFeedbackOnboarding(),
  featureFlagOnboarding: featureFlag(),
  logsOnboarding: logs,
  metricsOnboarding: metrics,
  profilingOnboarding: profiling,
  agentMonitoringOnboarding: agentMonitoring(),
  mcpOnboarding: mcp,
};
