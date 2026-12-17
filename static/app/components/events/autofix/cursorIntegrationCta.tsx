import {makeCodingAgentIntegrationCta} from './codingAgentIntegrationCta';
import {CodingAgentProvider} from './types';

export const CursorIntegrationCta = makeCodingAgentIntegrationCta({
  provider: 'cursor',
  target: CodingAgentProvider.CURSOR_BACKGROUND_AGENT,
  pluginId: 'cursor',
  displayName: 'Grok Build',
  headingName: 'Grok Build Cloud Agent',
  docsUrl: 'https://docs.sentry.io/organization/integrations/coding-agents/cursor/',
});
