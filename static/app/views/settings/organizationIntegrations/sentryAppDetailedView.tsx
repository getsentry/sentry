import {useCallback, useEffect, useMemo} from 'react';
import {useNavigate} from 'react-router';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconSubtract} from '@sentry/icons/subtract';
import {useQuery, useQueryClient} from '@tanstack/react-query';

import {SentryAppAvatar} from '@sentry/scraps/avatar';
import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {Flex} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {
  installSentryApp,
  uninstallSentryApp,
} from 'sentry/actionCreators/sentryAppInstallations';
import {sentryAppApiOptions} from 'sentry/actionCreators/sentryApps';
import {CircleIndicator} from 'sentry/components/circleIndicator';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import type {IntegrationFeature, SentryAppInstallation} from 'sentry/types/integrations';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getSpecialPermissions, toPermissions} from 'sentry/utils/consolidatedScopes';
import {getSentryAppInstallStatus} from 'sentry/utils/integrationUtil';
import {addQueryParamsToExistingUrl} from 'sentry/utils/queryString';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {testableWindowLocation} from 'sentry/utils/testableWindowLocation';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {sentryAppComponentsApiOptions} from 'sentry/utils/useSentryAppComponents';
import {NotFoundPage} from 'sentry/views/notFoundPage';

import {IntegrationLayout} from './detailedView/integrationLayout';
import {RequestIntegrationButton} from './integrationRequest/RequestIntegrationButton';
import {SplitInstallationIdModal} from './SplitInstallationIdModal';

function makeSentryAppInstallationsApiOptions({orgSlug}: {orgSlug: string}) {
  return apiOptions.as<SentryAppInstallation[]>()(
    '/organizations/$organizationIdOrSlug/sentry-app-installations/',
    {path: {organizationIdOrSlug: orgSlug}, staleTime: Infinity}
  );
}

export default function SentryAppDetailedView() {
  const {openModal} = useModal();

  const theme = useTheme();
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const organization = useOrganization();
  const {integrationSlug} = useParams<{integrationSlug: string}>();

  const {
    data: sentryApp,
    isPending: isSentryAppPending,
    isError: isSentryAppError,
    error: sentryAppError,
  } = useQuery({
    ...sentryAppApiOptions({appSlug: integrationSlug}),
    retry: false,
    staleTime: Infinity,
  });

  const {
    data: featureData = [],
    isPending: isFeatureDataPending,
    isError: isFeatureDataError,
  } = useQuery({
    ...apiOptions.as<IntegrationFeature[]>()(
      '/sentry-apps/$sentryAppIdOrSlug/features/',
      {path: {sentryAppIdOrSlug: integrationSlug}, staleTime: Infinity}
    ),
    retry: false,
  });

  const {
    data: appInstalls = [],
    isPending: isAppInstallsPending,
    isError: isAppInstallsError,
  } = useQuery({
    ...makeSentryAppInstallationsApiOptions({orgSlug: organization.slug}),
    retry: false,
  });

  const integrationType = 'sentry_app';
  const integrationName = sentryApp?.name ?? '';
  const description = sentryApp?.overview || '';
  const author = sentryApp?.author || '';
  const resourceLinks = useMemo(() => {
    if (sentryApp?.status !== 'published') {
      return [];
    }
    return [
      {
        title: 'Documentation',
        url: `https://docs.sentry.io/product/integrations/${integrationSlug}/`,
      },
    ];
  }, [sentryApp?.status, integrationSlug]);

  const install = useMemo(
    () => appInstalls.find(i => i.app.slug === sentryApp?.slug),
    [appInstalls, sentryApp?.slug]
  );

  const permissions = useMemo(
    () => toPermissions(sentryApp?.scopes || []),
    [sentryApp?.scopes]
  );
  const specialPermissions = useMemo(
    () => getSpecialPermissions(sentryApp?.scopes || []),
    [sentryApp?.scopes]
  );
  const hasStandardPermissions =
    permissions.read.length > 0 ||
    permissions.write.length > 0 ||
    permissions.admin.length > 0;
  const installationStatus = useMemo(() => getSentryAppInstallStatus(install), [install]);
  const isPending = isSentryAppPending || isFeatureDataPending || isAppInstallsPending;
  const isError = isSentryAppError || isFeatureDataError || isAppInstallsError;

  useEffect(() => {
    if (sentryApp?.status === 'internal') {
      navigate(`/settings/${organization.slug}/developer-settings/${integrationSlug}/`);
    }
  }, [sentryApp?.status, navigate, organization.slug, integrationSlug]);

  useEffect(() => {
    trackAnalytics('integrations.integration_viewed', {
      view: 'integrations_directory_integration_detail',
      integration: integrationSlug,
      integration_type: integrationType,
      already_installed: installationStatus !== 'Not Installed',
      organization,
      integration_tab: 'overview',
    });
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [sentryApp?.status, installationStatus, organization, integrationSlug]);

  const redirectUser = useCallback(
    (i: SentryAppInstallation) => {
      const queryParams = {
        installationId: i.uuid,
        code: i.code,
        orgSlug: organization.slug,
      };
      if (sentryApp?.redirectUrl) {
        const redirectUrl = addQueryParamsToExistingUrl(
          sentryApp.redirectUrl,
          queryParams
        );
        testableWindowLocation.assign(redirectUrl);
      }
    },
    [organization, sentryApp]
  );

  const handleInstall = useCallback(async () => {
    if (!sentryApp) {
      return;
    }
    trackAnalytics('integrations.installation_start', {
      view: 'integrations_directory_integration_detail',
      integration: integrationSlug,
      integration_type: integrationType,
      is_scm: false,
      already_installed: installationStatus !== 'Not Installed',
      organization,
      integration_status: sentryApp.status,
    });

    // installSentryApp adds a message on failure
    const newInstall = await installSentryApp(api, organization.slug, sentryApp);
    queryClient.invalidateQueries({
      queryKey: sentryAppComponentsApiOptions({orgSlug: organization.slug}).queryKey,
    });

    // installation is complete if the status is installed
    if (newInstall.status === 'installed') {
      trackAnalytics('integrations.installation_complete', {
        view: 'integrations_directory_integration_detail',
        integration: integrationSlug,
        integration_type: integrationType,
        is_scm: false,
        already_installed: installationStatus !== 'Not Installed',
        organization,
        integration_status: sentryApp.status,
      });
    }

    if (sentryApp.redirectUrl) {
      redirectUser(newInstall);
    } else {
      toast.success(t('%s successfully installed.', sentryApp.slug));
      queryClient.setQueryData(
        makeSentryAppInstallationsApiOptions({orgSlug: organization.slug}).queryKey,
        previous => {
          const existingData = previous?.json ?? [];
          return {
            ...previous,
            headers: previous?.headers ?? {},
            json: [newInstall, ...existingData],
          };
        }
      );

      // hack for split so we can show the install ID to users for them to copy
      // Will remove once the proper fix is in place
      if (['split', 'split-dev', 'split-testing'].includes(sentryApp.slug)) {
        openModal(deps => (
          <SplitInstallationIdModal {...deps} installationId={newInstall.uuid} />
        ));
      }
    }
  }, [
    api,
    organization,
    sentryApp,
    queryClient,
    installationStatus,
    integrationSlug,
    redirectUser,
    openModal,
  ]);

  const handleUninstall = useCallback(
    async (outgoingInstall: SentryAppInstallation) => {
      if (!sentryApp) {
        return;
      }

      try {
        await uninstallSentryApp(api, outgoingInstall);
        queryClient.invalidateQueries({
          queryKey: sentryAppComponentsApiOptions({orgSlug: organization.slug}).queryKey,
        });
        trackAnalytics('integrations.uninstall_completed', {
          view: 'integrations_directory_integration_detail',
          integration: integrationSlug,
          integration_type: integrationType,
          already_installed: installationStatus !== 'Not Installed',
          organization,
          integration_status: sentryApp.status,
        });
        queryClient.setQueryData(
          makeSentryAppInstallationsApiOptions({orgSlug: organization.slug}).queryKey,
          previous => {
            const existingData = previous?.json ?? [];
            return {
              ...previous,
              headers: previous?.headers ?? {},
              json: existingData.map((i): SentryAppInstallation =>
                i.app.slug === sentryApp.slug ? {...i, status: 'pending_deletion'} : i
              ),
            };
          }
        );
      } catch (error) {
        toast.error(t('Unable to uninstall %s', sentryApp.name));
      }
    },
    [
      api,
      sentryApp,
      queryClient,
      organization,
      integrationSlug,
      integrationType,
      installationStatus,
    ]
  );

  const recordUninstallClicked = useCallback(() => {
    trackAnalytics('integrations.uninstall_clicked', {
      view: 'integrations_directory_integration_detail',
      integration: integrationSlug,
      integration_type: integrationType,
      organization,
      integration_status: sentryApp?.status,
    });
  }, [integrationSlug, integrationType, organization, sentryApp?.status]);

  const renderPermissions = useCallback(() => {
    if (!hasStandardPermissions && specialPermissions.length === 0) {
      return null;
    }
    return (
      <PermissionWrapper>
        <Title>{t('Permissions')}</Title>
        {permissions.read.length > 0 && (
          <Flex>
            <Indicator />
            <Text key="read">
              {tct('[read] access to [resources] resources', {
                read: <strong>Read</strong>,
                resources: permissions.read.join(', '),
              })}
            </Text>
          </Flex>
        )}
        {permissions.write.length > 0 && (
          <Flex>
            <Indicator />
            <Text key="write">
              {tct('[read] and [write] access to [resources] resources', {
                read: <strong>Read</strong>,
                write: <strong>Write</strong>,
                resources: permissions.write.join(', '),
              })}
            </Text>
          </Flex>
        )}
        {permissions.admin.length > 0 && (
          <Flex>
            <Indicator />
            <Text key="admin">
              {tct('[admin] access to [resources] resources', {
                admin: <strong>Admin</strong>,
                resources: permissions.admin.join(', '),
              })}
            </Text>
          </Flex>
        )}
        {specialPermissions.map(permission => (
          <Flex key={permission.scope}>
            <Indicator />
            <Text>
              {tct('[label]: [summary]', {
                label: <strong>{permission.label}</strong>,
                summary: permission.summary,
              })}
            </Text>
          </Flex>
        ))}
      </PermissionWrapper>
    );
  }, [hasStandardPermissions, permissions, specialPermissions]);

  const renderTopButton = useCallback(
    (disabledFromFeatures: boolean, userHasAccess: boolean) => {
      const capitalizedSlug =
        integrationSlug.charAt(0).toUpperCase() + integrationSlug.slice(1);
      if (install?.status === 'pending_deletion') {
        return (
          <Button
            size="sm"
            disabled
            tooltipProps={{
              title: t('Deletion is in progress. This may take a few minutes.'),
              position: 'top',
            }}
            data-test-id="pending-deletion-button"
          >
            {t('Pending Deletion')}
          </Button>
        );
      }
      if (install) {
        return (
          <Confirm
            disabled={!userHasAccess}
            message={tct('Are you sure you want to uninstall the [slug] installation?', {
              slug: capitalizedSlug,
            })}
            onConfirm={() => handleUninstall(install)} // called when the user confirms the action
            onConfirming={recordUninstallClicked} // called when the confirm modal opens
            priority="danger"
          >
            <Button size="sm" data-test-id="sentry-app-uninstall">
              <IconSubtract style={{marginRight: theme.space.sm}} />
              {t('Uninstall')}
            </Button>
          </Confirm>
        );
      }

      if (userHasAccess) {
        // TODO: @sentaur-athena: Remove hardcoded github-deployment-gates after deleting the code
        return (
          <InstallButton
            data-test-id="install-button"
            disabled={
              disabledFromFeatures || integrationSlug === 'github-deployment-gates'
            }
            onClick={() => handleInstall()}
            variant="primary"
            size="sm"
            style={{marginLeft: theme.space.md}}
          >
            {t('Accept & Install')}
          </InstallButton>
        );
      }
      return (
        <RequestIntegrationButton
          name={integrationName}
          slug={integrationSlug}
          type={integrationType}
        />
      );
    },
    [
      handleInstall,
      handleUninstall,
      integrationName,
      integrationSlug,
      integrationType,
      install,
      recordUninstallClicked,
      theme.space,
    ]
  );

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isNotFoundError(sentryAppError)) {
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

  if (isError || !sentryApp) {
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
          integrationIcon={<SentryAppAvatar sentryApp={sentryApp} size={50} />}
          addInstallButton={
            <IntegrationLayout.AddInstallButton
              featureData={featureData}
              hideButtonIfDisabled={false}
              requiresAccess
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
          permissions={renderPermissions()}
        />
      }
    />
  );
}

const Text = styled('p')`
  margin: 0px ${p => p.theme.space.sm};
`;

const PermissionWrapper = styled('div')`
  padding-bottom: ${p => p.theme.space.xl};
`;

const Title = styled('p')`
  margin-bottom: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const Indicator = styled((p: any) => <CircleIndicator size={7} {...p} />)`
  align-self: center;
  color: ${p => p.theme.tokens.content.success};
`;

const InstallButton = styled(Button)`
  margin-left: ${p => p.theme.space.md};
`;
