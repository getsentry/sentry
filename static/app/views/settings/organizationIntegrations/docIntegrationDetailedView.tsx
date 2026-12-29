import {useCallback, useEffect, useMemo} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconOpen} from '@sentry/icons/open';
import {useQuery} from '@tanstack/react-query';

import {DocIntegrationAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {ExternalLink} from '@sentry/scraps/link';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {DocIntegration} from 'sentry/types/integrations';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {IntegrationLayout} from './detailedView/integrationLayout';

export default function DocIntegrationDetailsView() {
  const theme = useTheme();
  const organization = useOrganization();
  const {integrationSlug} = useParams<{integrationSlug: string}>();

  const {
    data: doc,
    error,
    isPending,
  } = useQuery({
    ...apiOptions.as<DocIntegration>()('/doc-integrations/$docIntegrationIdOrSlug/', {
      path: {docIntegrationIdOrSlug: integrationSlug},
      staleTime: Infinity,
    }),
    retry: false,
  });

  const integrationType = 'document';
  const description = doc?.description ?? '';
  const author = doc?.author ?? '';
  const installationStatus = null;
  const resourceLinks = useMemo(() => doc?.resources ?? [], [doc]);
  const integrationName = doc?.name ?? '';
  const featureData = useMemo(() => doc?.features ?? [], [doc]);

  useEffect(() => {
    trackAnalytics('integrations.integration_viewed', {
      view: 'integrations_directory_integration_detail',
      integration: integrationSlug,
      integration_type: integrationType,
      already_installed: installationStatus !== 'Not Installed',
      organization,
      integration_tab: 'overview',
    });
  }, [integrationSlug, integrationType, installationStatus, organization]);

  const renderTopButton = useCallback(() => {
    if (!doc) {
      return null;
    }
    return (
      <ExternalLink
        href={doc.url}
        onClick={() => {
          trackAnalytics('integrations.installation_start', {
            view: 'integrations_directory_integration_detail',
            integration: integrationSlug,
            integration_type: integrationType,
            is_scm: false,
            already_installed: installationStatus !== 'Not Installed',
            organization,
          });
        }}
        data-test-id="learn-more"
      >
        <LearnMoreButton
          size="sm"
          variant="primary"
          style={{marginLeft: theme.space.md}}
          icon={<StyledIconOpen />}
        >
          {t('Learn More')}
        </LearnMoreButton>
      </ExternalLink>
    );
  }, [
    doc,
    integrationSlug,
    integrationType,
    installationStatus,
    organization,
    theme.space,
  ]);

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isNotFoundError(error)) {
    return (
      <NotFoundPage
        title={t('Unknown Integration')}
        parent={t('Integrations')}
        returnTo={{
          label: t('Go to integrations'),
          to: `/settings/${organization.slug}/integrations/`,
        }}
      />
    );
  }

  if (!doc) {
    return <LoadingError message={t('There was an error loading this integration.')} />;
  }

  return (
    <IntegrationLayout.Body
      title={integrationName}
      alert={null}
      topSection={
        <IntegrationLayout.TopSection
          featureData={featureData}
          integrationName={integrationName}
          installationStatus={installationStatus}
          integrationIcon={<DocIntegrationAvatar docIntegration={doc} size={50} />}
          addInstallButton={
            <IntegrationLayout.AddInstallButton
              featureData={featureData}
              hideButtonIfDisabled={false}
              requiresAccess={false}
              renderTopButton={renderTopButton}
            />
          }
          additionalCTA={null}
        />
      }
      tabs={null}
      content={
        <IntegrationLayout.InformationCard
          integrationSlug={integrationSlug}
          description={description}
          featureData={featureData}
          author={author}
          resourceLinks={resourceLinks}
          permissions={null}
        />
      }
    />
  );
}

const LearnMoreButton = styled(Button)`
  margin-left: ${p => p.theme.space.md};
`;

const StyledIconOpen = styled(IconOpen)`
  transition: 0.1s linear color;
  margin: 0 ${p => p.theme.space.xs};
  position: relative;
  top: 1px;
`;
