import {ExternalLink} from '@sentry/scraps/link';

import type {
  ContentBlock,
  DocsParams,
} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {tct} from 'sentry/locale';
import {getWizardSnippet} from 'sentry/utils/gettingStartedDocs/wizardSnippet';

export function getConfigStep({organization, project}: DocsParams): ContentBlock[] {
  return [
    {
      type: 'text',
      text: tct(
        'Configure your app automatically by running the [wizardLink:Sentry wizard] in the root of your project.',
        {
          wizardLink: (
            <ExternalLink href="https://docs.sentry.io/platforms/javascript/guides/sveltekit/#install" />
          ),
        }
      ),
    },
    {
      type: 'code',
      language: 'bash',
      code: getWizardSnippet('sveltekit', {organization, project}),
    },
  ];
}
