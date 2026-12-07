import {Fragment} from 'react';
import {Outlet, useMatches, useOutletContext} from 'react-router';
import {IconOpen} from '@sentry/icons/open';
import {useQuery} from '@tanstack/react-query';

import SeerConfigBug1 from 'sentry-images/spot/seer-config-bug-1.svg';

import {LinkButton} from '@sentry/scraps/button';
import {Image} from '@sentry/scraps/image';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text, Heading} from '@sentry/scraps/text';

import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {useIsSeerSupportedProvider} from 'sentry/components/events/autofix/utils';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Redirect} from 'sentry/components/redirect';
import {t, tct} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useShowAutomationSteps} from 'sentry/utils/seer/automationSteps';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {orgHasNewSeerPlan} from 'sentry/utils/seer/orgHasNewSeerPlan';
import {orgNeedsSeerTrial} from 'sentry/utils/seer/orgNeedsSeerTrial';
import {showNewSeer} from 'sentry/utils/seer/showNewSeer';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

type SeerSCMRequiredOutletContext = {missingRepository: boolean};

/**
 * Whether the org has no repository, for pages the gate renders anyway. We pass no
 * context when the org has a repository or the gate doesn't apply.
 */
export function useSeerMissingRepository(): boolean {
  return (
    useOutletContext<SeerSCMRequiredOutletContext | undefined>()?.missingRepository ??
    false
  );
}

export default function SeerAutomationSCMRequired() {
  const organization = useOrganization();
  const showAutomationSteps = useShowAutomationSteps();
  const subtitleLinks = {
    autofix: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/autofix/" />
    ),
    docs: (
      <ExternalLink href="https://docs.sentry.io/product/ai-in-sentry/seer/#seer-capabilities" />
    ),
  };
  const {hasFreeAutofixAccess, isLoading: isSetupLoading} = useOrganizationSeerSetup();

  const hasNewSeerPlan = orgHasNewSeerPlan(organization);
  const hasCodeReviewBeta = organization.features.includes('code-review-beta');
  const isSeerSupportedProvider = useIsSeerSupportedProvider();

  const {
    data: supportedIntegrations,
    isError,
    isPending,
  } = useQuery({
    ...apiOptions.as<Integration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {integrationType: 'source_code_management'},
        staleTime: 0,
      }
    ),
    enabled: showNewSeer(organization),
    select: response =>
      response.json.filter(integration =>
        isSeerSupportedProvider({
          id: integration.provider.key,
          name: integration.provider.name,
        })
      ) ?? [],
  });

  const seerSections = useMatches().map(
    match => (match.handle as {seerSection?: string} | undefined)?.seerSection
  );
  if (seerSections.includes('autofix')) {
    if (isSetupLoading) {
      return <LoadingIndicator />;
    }
    if (hasFreeAutofixAccess) {
      return <Outlet />;
    }
  }

  if (!showNewSeer(organization) && !hasCodeReviewBeta) {
    return <Redirect to={normalizeUrl(`/settings/${organization.slug}/seer/`)} />;
  }

  if (orgNeedsSeerTrial(organization)) {
    return <Redirect to={normalizeUrl(`/settings/${organization.slug}/seer/trial/`)} />;
  }

  if (!hasNewSeerPlan) {
    return <Outlet />;
  }

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError />;
  }

  if (!supportedIntegrations.length) {
    // Token-billed orgs use Advanced settings without a repository, so we render the page
    // and let it gate the settings that need one.
    if (seerSections.includes('advanced') && isTokenBilledSeerEnabled(organization)) {
      const context: SeerSCMRequiredOutletContext = {missingRepository: true};
      return <Outlet context={context} />;
    }
    return (
      <Fragment>
        <SettingsPageHeader
          title={t('Connect a repository')}
          subtitle={
            showAutomationSteps
              ? tct(
                  'Seer requires access to your source code. [autofix:Autofix] will triage your Issues as they are created, and can automatically send them to a coding agent for Root Cause Analysis, Solution generation, and PR creation. [docs:Read the docs] to learn what Seer can do.',
                  subtitleLinks
                )
              : tct(
                  'Seer requires access to your source code. [autofix:Autofix] uses your code to find the Root Cause of an issue, generate a Solution, and open a PR. [docs:Read the docs] to learn what Seer can do.',
                  subtitleLinks
                )
          }
        />
        <Container display="flex" padding="2xl" borderColor="primary" radius="md">
          <Flex flexGrow={1} justify="center">
            <Flex align="center" justify="center" gap="2xl">
              <Flex>
                <Image src={SeerConfigBug1} alt="" height="132px" />
              </Flex>
              <Stack gap="xl" maxWidth="330px">
                <Heading as="h3" size="lg">
                  {t('Connect a repository')}
                </Heading>
                <Text variant="muted" size="md">
                  {t(
                    'Seer requires you to have GitHub or GitLab repositories connected in order to run.'
                  )}
                </Text>
                <Flex>
                  <LinkButton
                    variant="primary"
                    size="md"
                    icon={<IconOpen />}
                    to={`/settings/${organization.slug}/repos/`}
                  >
                    {t('Manage repositories')}
                  </LinkButton>
                </Flex>
              </Stack>
            </Flex>
          </Flex>
        </Container>
      </Fragment>
    );
  }

  return <Outlet />;
}
