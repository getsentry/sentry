import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';

import {getWizardCommands, getWizardSnippet} from './wizardSnippet';

export function getWizardInstallSnippet({
  platform,
  params,
}: {
  params: DocsParams;
  platform: 'ios' | 'android' | 'flutter';
}) {
  const wizardCommands = getWizardCommands('sentry', platform, params);

  const isWindows =
    typeof navigator !== 'undefined' && navigator.userAgent.includes('Win');

  // Define all installation options
  const installOptions = [
    {
      label: 'brew',
      value: 'brew',
      language: 'bash',
      code: `brew install getsentry/tools/sentry${params.isSelfHosted ? '\n' : ' && '}${wizardCommands}`,
    },
    {
      label: 'macOS / Linux',
      value: 'install-script',
      language: 'bash',
      code: `curl https://cli.sentry.dev/install -fsS | bash
# Then, in a new terminal:
${wizardCommands}`,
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
${wizardCommands}`,
    },
  ];

  // If user is on Windows, move the Windows option to the beginning
  if (isWindows) {
    const windowsOption = installOptions.pop()!;
    installOptions.unshift(windowsOption);
  }

  return installOptions;
}
