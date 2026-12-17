import type {Docs} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {agentMonitoring} from 'sentry/gettingStartedDocs/node/agentMonitoring';
import {featureFlag} from 'sentry/gettingStartedDocs/node/featureFlag';
import {
  getFeedbackSnippet,
  getServerFeedbackOnboarding,
} from 'sentry/gettingStartedDocs/node/feedback';

import {crashReport} from './crashReport';
import {logs} from './logs';
import {mcp} from './mcp';
import {metrics} from './metrics';
import {onboarding} from './onboarding';
import {platformOptions, type PlatformOptions} from './utils';

export const docs: Docs<PlatformOptions> = {
  onboarding,
  platformOptions,
  feedbackOnboardingCrashApi: getServerFeedbackOnboarding({
    userFeedback: {
      type: 'code',
      language: 'javascript',
      code: getFeedbackSnippet('@sentry/cloudflare'),
    },
    agentDocs:
      'https://docs.sentry.io/platforms/javascript/guides/cloudflare/mcp-monitoring/agent-feedback/#manual-setup',
  }),
  crashReportOnboarding: crashReport,
  featureFlagOnboarding: featureFlag({packageName: '@sentry/cloudflare'}),
  logsOnboarding: logs,
  agentMonitoringOnboarding: agentMonitoring({packageName: '@sentry/cloudflare'}),
  mcpOnboarding: mcp,
  metricsOnboarding: metrics,
};
