import {useCallback, useEffect, useRef, useState} from 'react';
import {useMutation, useQuery} from '@tanstack/react-query';

import commitImage from 'sentry-images/spot/releases-tour-commits.svg';
import emailImage from 'sentry-images/spot/releases-tour-email.svg';
import resolutionImage from 'sentry-images/spot/releases-tour-resolution.svg';
import statsImage from 'sentry-images/spot/releases-tour-stats.svg';

import {SentryAppAvatar} from '@sentry/scraps/avatar';
import {LinkButton} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {
  CompactSelect,
  MenuComponents,
  type SelectOption,
} from '@sentry/scraps/compactSelect';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {openCreateReleaseIntegration} from 'sentry/actionCreators/modal';
import {sentryAppsApiOptions} from 'sentry/actionCreators/sentryApps';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {TourStep} from 'sentry/components/modals/featureTourModal';
import {TourImage, TourText} from 'sentry/components/modals/featureTourModal';
import {CopyMarkdownButton} from 'sentry/components/onboarding/gettingStartedDoc/onboardingCopyMarkdownButton';
import {simpleHtmlToMarkdown} from 'sentry/components/onboarding/utils/stepsToMarkdown';
import {Panel} from 'sentry/components/panels/panel';
import {t, tct} from 'sentry/locale';
import type {SentryApp} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import type {NewInternalAppApiToken} from 'sentry/types/user';
import {trackAnalytics} from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

const releasesSetupUrl = 'https://docs.sentry.io/product/releases/';

const docsLink = (
  <LinkButton external href={releasesSetupUrl}>
    {t('Setup')}
  </LinkButton>
);

export const RELEASES_TOUR_STEPS: TourStep[] = [
  {
    title: t('Suspect Commits'),
    image: <TourImage src={commitImage} />,
    body: (
      <TourText>
        {t(
          'Sentry suggests which commit caused an issue and who is likely responsible so you can triage.'
        )}
      </TourText>
    ),
    actions: docsLink,
  },
  {
    title: t('Release Stats'),
    image: <TourImage src={statsImage} />,
    body: (
      <TourText>
        {t(
          'Get an overview of the commits in each release, and which issues were introduced or fixed.'
        )}
      </TourText>
    ),
    actions: docsLink,
  },
  {
    title: t('Easily Resolve'),
    image: <TourImage src={resolutionImage} />,
    body: (
      <TourText>
        {t(
          'Automatically resolve issues by including the issue number in your commit message.'
        )}
      </TourText>
    ),
    actions: docsLink,
  },
  {
    title: t('Deploy Emails'),
    image: <TourImage src={emailImage} />,
    body: (
      <TourText>
        {t(
          'Receive email notifications about when your code gets deployed. This can be customized in settings.'
        )}
      </TourText>
    ),
  },
];

type Props = {organization: Organization; project: Project};

export function ReleasesPromo({organization, project}: Props) {
  const {data, isPending} = useQuery(
    sentryAppsApiOptions({orgSlug: organization.slug, status: 'internal'})
  );

  const {mutateAsync: createToken} = useMutation({
    mutationFn: (sentryAppSlug: string) =>
      fetchMutation<NewInternalAppApiToken>({
        url: getApiUrl('/sentry-apps/$sentryAppIdOrSlug/api-tokens/', {
          path: {sentryAppIdOrSlug: sentryAppSlug},
        }),
        method: 'POST',
      }),
  });
  const containerRef = useRef<HTMLDivElement>(null);
  const [tokenForApp, setTokenForApp] = useState<{slug: string; token: string} | null>(
    null
  );
  const [apps, setApps] = useState<SentryApp[]>([]);
  const [selectedApp, setSelectedApp] = useState<SentryApp | null>(null);
  const inflightSlugRef = useRef<string | null>(null);

  const token =
    tokenForApp && tokenForApp.slug === selectedApp?.slug ? tokenForApp.token : null;

  useEffect(() => {
    if (!isPending && data) {
      // oxlint-disable-next-line react/set-state-in-effect
      setApps(data);
    }
  }, [isPending, data]);

  useEffect(() => {
    trackAnalytics('releases.quickstart_viewed', {organization, project_id: project.id});
    // eslint-disable-next-line react-hooks/exhaustive-deps, react/exhaustive-effect-dependencies
  }, []);

  const getMarkdown = useCallback(() => {
    if (!containerRef.current) {
      return '';
    }
    try {
      return simpleHtmlToMarkdown(containerRef.current.innerHTML);
    } catch {
      return '';
    }
  }, []);

  const trackQuickstartCopy = useCallback(() => {
    trackAnalytics('releases.quickstart_copied', {organization, project_id: project.id});
  }, [organization, project]);

  const trackQuickstartCreatedIntegration = (integration: SentryApp) => {
    trackAnalytics('releases.quickstart_create_integration.success', {
      organization,
      project_id: project.id,
      integration_uuid: integration.uuid,
    });
  };

  const trackCreateIntegrationModalClose = useCallback(() => {
    trackAnalytics('releases.quickstart_create_integration_modal.close', {
      organization,
      project_id: project.id,
    });
  }, [organization, project.id]);

  const generateAndSetNewToken = async (sentryAppSlug: string) => {
    inflightSlugRef.current = sentryAppSlug;
    try {
      const newToken = await generateToken(sentryAppSlug);
      if (inflightSlugRef.current !== sentryAppSlug) {
        return;
      }
      setTokenForApp({slug: sentryAppSlug, token: newToken});
    } catch {
      if (inflightSlugRef.current !== sentryAppSlug) {
        return;
      }
      const app = apps.find(a => a.slug === sentryAppSlug);
      toast.error(
        tct('Unable to generate token for [name].', {name: app?.name ?? sentryAppSlug})
      );
      setSelectedApp(null);
    }
  };

  const generateToken = async (sentryAppSlug: string) => {
    const newToken = await createToken(sentryAppSlug);
    return newToken.token;
  };

  const makeAppOption = (app: SentryApp): SelectOption<string> => {
    return {
      value: app.slug,
      leadingItems: <SentryAppAvatar sentryApp={app} size={16} />,
      textValue: app.name,
      label: app.name,
    };
  };

  const setupExample = `# Install the cli
curl -sL https://sentry.io/get-cli/ | sh

# Setup configuration values
export SENTRY_AUTH_TOKEN=${
    token && selectedApp
      ? `${token} # From internal integration: ${selectedApp.name}`
      : selectedApp
        ? '[generating token...]'
        : '[select an integration above]'
  }
export SENTRY_ORG=${organization.slug}
export SENTRY_PROJECT=${project.slug}
VERSION=$(sentry release propose-version --json | jq -r .version)

# Workflow to create releases
sentry release create "$VERSION"
sentry release set-commits "$VERSION" --auto
sentry release finalize "$VERSION"`;

  if (isPending) {
    return <LoadingIndicator />;
  }

  const canMakeIntegration = organization.access.includes('org:integrations');
  const canGenerateToken = organization.access.includes('org:write');
  const generateTokenDisabledReason = t(
    'You must be an organization owner or manager to generate an integration token.'
  );

  return (
    <Panel>
      <Stack padding="xl" gap="xl">
        <Flex align="center" justify="between">
          <Heading as="h2">{t('Set up Releases')}</Heading>
          <LinkButton size="sm" href={releasesSetupUrl} external>
            {t('Full Documentation')}
          </LinkButton>
        </Flex>
        <Text>
          {t(
            'Find which release caused an issue, apply source maps, and get notified about your deploys.'
          )}
        </Text>
        <Text>
          {t(
            'Select an Integration to provide your Auth Token, then add the following script to your CI config when you deploy your application.'
          )}
        </Text>

        <Flex justify="between" align="center">
          <CompactSelect
            style={{minWidth: 0}}
            size="sm"
            options={apps.map(makeAppOption)}
            value={selectedApp?.slug}
            emptyMessage={t('No Integrations')}
            search
            disabled={!canGenerateToken}
            menuFooter={({closeOverlay}) => (
              <MenuComponents.CTAButton
                tooltipProps={{
                  title: canMakeIntegration
                    ? undefined
                    : t(
                        'You must be an organization owner, manager or admin to create an integration.'
                      ),
                }}
                disabled={!canMakeIntegration}
                onClick={() => {
                  closeOverlay();
                  openCreateReleaseIntegration({
                    organization,
                    project,
                    onCreateSuccess: (app: SentryApp) => {
                      setApps([app, ...apps]);
                      setSelectedApp(app);
                      generateAndSetNewToken(app.slug);
                      trackQuickstartCreatedIntegration(app);
                    },
                    onCancel: trackCreateIntegrationModalClose,
                  });
                }}
              >
                {t('Add New Integration')}
              </MenuComponents.CTAButton>
            )}
            trigger={triggerProps => (
              <OverlayTrigger.Button
                {...triggerProps}
                prefix={selectedApp ? t('Token From') : undefined}
                tooltipProps={{
                  title: canGenerateToken ? undefined : generateTokenDisabledReason,
                }}
              >
                {selectedApp ? triggerProps.children : t('Select Integration')}
              </OverlayTrigger.Button>
            )}
            onChange={option => {
              const app = apps.find(i => i.slug === option.value)!;
              setSelectedApp(app);
              generateAndSetNewToken(app.slug);
            }}
          />
          <CopyMarkdownButton
            borderless
            getMarkdown={getMarkdown}
            source="releases_quickstart"
          />
        </Flex>
        <div ref={containerRef}>
          <CodeBlock
            dark
            language="bash"
            hideCopyButton={!token || !selectedApp}
            onCopy={trackQuickstartCopy}
          >
            {setupExample}
          </CodeBlock>
        </div>
      </Stack>
    </Panel>
  );
}
