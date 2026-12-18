import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {
  getWizardArgs,
  getWizardSnippet,
} from 'sentry/utils/gettingStartedDocs/wizardSnippet';

export function getWizardInstallSnippet({
  platform,
  params,
}: {
  params: DocsParams;
  platform: 'ios' | 'android' | 'flutter';
}) {
  const wizardArgs = getWizardArgs(platform, params);

  const isWindows =
    typeof navigator !== 'undefined' && navigator.userAgent.includes('Win');

  // Define all installation options
  const installOptions = [
    {
      label: 'brew',
      value: 'brew',
      language: 'bash',
      code: `brew install getsentry/tools/sentry && sentry wizard ${wizardArgs}`,
    },
    {
      label: 'macOS / Linux',
      value: 'install-script',
      language: 'bash',
      code: `curl https://cli.sentry.dev/install -fsS | bash
# Then, in a new terminal:
sentry wizard ${wizardArgs}`,
    },
    {
      label: 'npx',
      value: 'npx',
      language: 'bash',
      code: getWizardSnippet(platform, params),
    },
    {
      label: 'Windows',
      value: 'windows',
      language: 'powershell',
      code: `irm https://cli.sentry.dev/install.ps1 | iex
# Then, in a new terminal:
sentry wizard ${wizardArgs}`,
    },
  ];

  // If user is on Windows, move the Windows option to the beginning
  if (isWindows) {
    const windowsOption = installOptions.pop()!;
    installOptions.unshift(windowsOption);
  }

  return installOptions;
}
