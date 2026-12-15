import {Outlet} from 'react-router';
import {IconSettings} from '@sentry/icons/settings';

import {LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {SeerProjectTable} from 'sentry/components/seer/projectTable/seerProjectTable';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {useShowAutomationSteps} from 'sentry/utils/seer/automationSteps';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {SeerSettingsPageBanners} from 'getsentry/views/seerAutomation/components/seerSettingsPageBanners';

export default function SeerAutomationProjects() {
  const location = useLocation();
  const organization = useOrganization();
  const showAutomationSteps = useShowAutomationSteps();
  const subtitleLinks = {
    rca: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/autofix/#root-cause-analysis" />
    ),
    docs: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/#seer-capabilities" />
    ),
  };

  return (
    <AnalyticsArea name="projects">
      <SentryDocumentTitle title={t('Autofix')} />
      <SettingsPageHeader
        title={t('Autofix')}
        action={
          <LinkButton
            size="sm"
            icon={<IconSettings />}
            to={{
              pathname: `/settings/${organization.slug}/seer/projects/defaults/`,
              query: location.query,
            }}
          >
            {t('Defaults')}
          </LinkButton>
        }
        subtitle={
          showAutomationSteps
            ? isTokenBilledSeerEnabled(organization)
              ? tct(
                  'Configure [rca:Autofix] for your projects. Seer reads code from the repositories linked to each project, which gives the coding agent context for Root Cause Analysis, Solution generation, and PR creation. Enable Autofix Handoff to automatically process and fix actionable issues as they are detected. [docs:Read the docs] to learn what Seer can do.',
                  subtitleLinks
                )
              : tct(
                  'Configure [rca:Autofix] by connecting your repositories with projects. Connecting your source code is required and gives the coding agent context for Root Cause Analysis, Solution generation, and PR creation. Enable Autofix Handoff to automatically process and fix actionable issues as they are detected. [docs:Read the docs] to learn what Seer can do.',
                  subtitleLinks
                )
            : tct(
                'Configure [rca:Autofix] for your projects. Seer reads code from the repositories linked to each project, which gives the coding agent context for Root Cause Analysis, Solution generation, and PR creation. Run Autofix on any issue to find its root cause and propose a fix. [docs:Read the docs] to learn what Seer can do.',
                subtitleLinks
              )
        }
      />
      <Stack gap="lg" flex="1" minHeight="0" contain="size">
        <SeerSettingsPageBanners />
        <SeerProjectTable />
      </Stack>
      <Outlet />
    </AnalyticsArea>
  );
}
