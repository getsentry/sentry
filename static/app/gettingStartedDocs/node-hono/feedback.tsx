import {
  getFeedbackSnippet,
  getServerFeedbackOnboarding,
} from 'sentry/gettingStartedDocs/node/feedback';

import {platformOptions} from './utils';

export const feedback = getServerFeedbackOnboarding({
  userFeedback: {
    type: 'code',
    tabs: platformOptions.runtime.items.map(({label, value}) => ({
      label,
      language: 'javascript',
      code: getFeedbackSnippet(`@sentry/hono/${value}`),
    })),
  },
  agentDocs:
    'https://docs.sentry.io/platforms/javascript/guides/node/mcp-monitoring/agent-feedback/#manual-setup',
});
