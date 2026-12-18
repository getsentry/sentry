import {ExternalLink} from '@sentry/scraps/link';

import type {ContentBlock} from 'sentry/components/onboarding/gettingStartedDoc/contentBlocks/types';
import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {tct} from 'sentry/locale';

export function getConfigStep({
  isSelfHosted,
  organization,
  project,
}: DocsParams): ContentBlock[] {
  const urlParam = isSelfHosted ? '' : '--saas';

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
      code: `npx @sentry/wizard@latest -i sveltekit ${urlParam}  --org ${organization.slug} --project ${project.slug}`,
    },
  ];
}
