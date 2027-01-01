import {Fragment, useCallback, useMemo} from 'react';
import {useNavigate} from 'react-router';
import {
  mutationOptions,
  useMutation,
  useQueryClient,
  useQuery,
} from '@tanstack/react-query';
import {parseAsString, parseAsStringLiteral, useQueryState} from 'nuqs';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {Button} from '@sentry/scraps/button';
import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {OverrideOrDefault} from 'sentry/components/overrideOrDefault';
import {Panel} from 'sentry/components/panels/panel';
import {PanelItem} from 'sentry/components/panels/panelItem';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import type {
  Integration,
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getSlackUpgradeModalParams} from 'sentry/utils/integrations/slackUpgradeModalParams';
import {
  openGithubPermissionsUpdateModal,
  useAutoOpenPermissionsModal,
} from 'sentry/utils/integrations/useAutoOpenPermissionsModal';
import {
  canManageIntegrations,
  getAlertText,
  getIntegrationStatus,
  integrationRequiresUpgrade,
  isScmProvider,
} from 'sentry/utils/integrationUtil';
import {fetchMutation} from 'sentry/utils/queryClient';
import {isNotFoundError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {NotFoundPage} from 'sentry/views/notFoundPage';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import type {AlertType, IntegrationTab} from './detailedView/integrationLayout';
import {IntegrationLayout} from './detailedView/integrationLayout';
import {AddIntegrationButton} from './addIntegrationButton';
import {InstalledIntegration} from './installedIntegration';
import {IntegrationButton} from './integrationButton';
import {IntegrationContext} from './integrationContext';
import {IntegrationHealthSummary} from './integrationHealthSummary';
import {isIntegrationBroken, useIntegrationHealth} from './useIntegrationHealth';

// Show the features tab if the org has features for the integration
const integrationFeatures = ['slack'];

const FirstPartyIntegrationAlert = OverrideOrDefault({
  overrideName: 'component:first-party-integration-alert',
  defaultComponent: () => null,
});

const FirstPartyIntegrationAdditionalCTA = OverrideOrDefault({
  overrideName: 'component:first-party-integration-additional-cta',
  defaultComponent: () => null,
});

function IntegrationUpgradeButton({
  onInstall,
  onSelectConfigurations,
  organization,
  outdatedConfigurations,
  provider,
}: {
  onInstall: (integration: Integration) => void;
  onSelectConfigurations: () => void;
  organization: Organization;
  outdatedConfigurations: OrganizationIntegration[];
  provider?: IntegrationProvider;
}) {
  if (!canManageIntegrations(organization)) {
    return (
      <Tooltip title={t('You must be an organization owner, manager or admin to update')}>
        <Button size="xs" variant="primary" disabled>
          {t('Update')}
        </Button>
      </Tooltip>
    );
  }

  const [outdatedConfiguration] = outdatedConfigurations;

  if (outdatedConfigurations.length !== 1 || !provider || !outdatedConfiguration) {
    return (
      <Button size="xs" variant="primary" onClick={onSelectConfigurations}>
        {t('Update')}
      </Button>
    );
  }

  return provider.key === 'github' ? (
    <Button
      size="xs"
      variant="primary"
      onClick={() => openGithubPermissionsUpdateModal(outdatedConfiguration)}
      data-test-id="integration-upgrade-button"
    >
      {t('Update now')}
    </Button>
  ) : (
    <AddIntegrationButton
      provider={provider}
      organization={organization}
      onAddIntegration={onInstall}
      modalParams={
        provider.key === 'slack'
          ? getSlackUpgradeModalParams(outdatedConfiguration.missingFeatures)
          : undefined
      }
      analyticsParams={{
        view: 'integrations_directory_integration_detail',
        already_installed: true,
      }}
      buttonText={t('Update now')}
      variant="primary"
      size="xs"
      data-test-id="integration-upgrade-button"
    />
  );
}

const slackFeaturesSchema = z.object({
  issueAlertsThreadFlag: z.boolean(),
  metricAlertsThreadFlag: z.boolean(),
});

function getOrgMutationOptions(organization: Organization) {
  const orgEndpoint = getApiUrl('/organizations/$organizationIdOrSlug/', {
    path: {organizationIdOrSlug: organization.slug},
  });
  return mutationOptions({
    mutationFn: (data: Partial<Organization>) =>
      fetchMutation<Organization>({method: 'PUT', url: orgEndpoint, data}),
    onSuccess: data => updateOrganization(data),
  });
}

export type IntegrationInformation = {providers: IntegrationProvider[]};

function makeIntegrationApiOptions({
  orgSlug,
  integrationSlug,
}: {
  integrationSlug: string;
  orgSlug: string;
}) {
  return apiOptions.as<OrganizationIntegration[]>()(
    '/organizations/$organizationIdOrSlug/integrations/',
    {
      path: {organizationIdOrSlug: orgSlug},
      query: {provider_key: integrationSlug, includeConfig: 0},
      staleTime: 0,
    }
  );
}

const tabs: IntegrationTab[] = ['overview', 'configurations', 'features'];
const tabsWithoutFeatures = tabs.filter(tab => tab !== 'features');
const tabTitles: Record<IntegrationTab, string> = {
  overview: t('Overview'),
  configurations: t('Configurations'),
  features: t('Features'),
};

export default function IntegrationDetailedView() {
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useQueryState(
    'tab',
    parseAsStringLiteral(tabs).withDefault('overview').withOptions({history: 'push'})
  );
  const [referrer] = useQueryState('referrer', parseAsString);
  const navigate = useNavigate();
  const organization = useOrganization();
  const {integrationSlug} = useParams<{integrationSlug: string}>();

  const {
    data: information,
    isPending: isInformationPending,
    isError: isInformationError,
    error: informationError,
  } = useQuery({
    ...apiOptions.as<IntegrationInformation>()(
      '/organizations/$organizationIdOrSlug/config/integrations/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {provider_key: integrationSlug},
        staleTime: Infinity,
      }
    ),

    retry: false,
  });

  const {
    data: configurations = [],
    isPending: isConfigurationsPending,
    isFetching: isConfigurationsFetching,
    // A failed refetch keeps the list that's already on the page.
    isLoadingError: isConfigurationsError,
  } = useQuery({
    ...makeIntegrationApiOptions({orgSlug: organization.slug, integrationSlug}),
    retry: false,
  });

  const {
    healthById,
    checkStatusById,
    checkAgain,
    refreshHealth,
    awaitReconnectCheck,
    cancelCheck,
  } = useIntegrationHealth(organization, configurations);

  const integrationType = 'first_party';
  const provider = information?.providers[0];
  const displayTabs =
    !provider || integrationFeatures.includes(provider.key) ? tabs : tabsWithoutFeatures;
  const displayedTab = displayTabs.includes(activeTab) ? activeTab : 'overview';

  const description = provider?.metadata.description ?? '';
  const author = provider?.metadata.author ?? '';
  const resourceLinks = useMemo(() => {
    return [
      {url: provider?.metadata.source_url ?? '', title: 'View Source'},
      {url: provider?.metadata.issue_url ?? '', title: 'Report Issue'},
    ];
  }, [provider]);
  const alerts = useMemo(() => {
    // The server response for integration installations includes old icon CSS classes
    // We map those to the currently in use values to their react equivalents
    // and fallback to IconFlag just in case.
    const alertList: AlertType[] = (provider?.metadata.aspects.alerts || []).map(
      alert => ({variant: alert.variant ?? 'muted', text: alert.text, icon: alert.icon})
    );

    if (!provider?.canAdd && provider?.metadata.aspects.externalInstall) {
      alertList.push({
        variant: 'warning',
        text: provider?.metadata.aspects.externalInstall.noticeText,
      });
    }
    return alertList;
  }, [provider]);

  const alertText = getAlertText(configurations);

  const outdatedConfigurations = useMemo(
    () => configurations.filter(integrationRequiresUpgrade),
    [configurations]
  );

  const installationStatus = useMemo(() => {
    const statusList = configurations?.map(getIntegrationStatus);
    // if we have conflicting statuses, we have a priority order
    if (statusList.includes('active')) {
      return 'Installed';
    }
    if (statusList.includes('disabled')) {
      return 'Disabled';
    }
    if (statusList.includes('pending_deletion')) {
      return 'Pending Deletion';
    }
    return 'Not Installed';
  }, [configurations]);
  const integrationName = provider?.name ?? '';
  const navigationTabTitle = <BreadcrumbTitle title={tabTitles[displayedTab]} />;
  const featureData = useMemo(() => {
    return provider?.metadata.features ?? [];
  }, [provider]);

  const onTabChange = useCallback(
    (tab: IntegrationTab) => {
      setActiveTab(tab);
      trackAnalytics('integrations.integration_tab_clicked', {
        view: 'integrations_directory_integration_detail',
        integration: integrationSlug,
        integration_type: integrationType,
        already_installed: installationStatus !== 'Not Installed', // pending counts as installed here
        organization,
        integration_tab: tab,
      });
    },
    [setActiveTab, integrationSlug, integrationType, installationStatus, organization]
  );

  const renderTabs = useCallback(() => {
    return (
      <IntegrationLayout.Tabs
        tabs={displayTabs}
        activeTab={displayedTab}
        onTabChange={onTabChange}
      />
    );
  }, [displayTabs, displayedTab, onTabChange]);

  useAutoOpenPermissionsModal({
    provider,
    organization,
    outdatedConfigurations,
    isConfigurationsLoading: isConfigurationsPending || isConfigurationsFetching,
  });

  const onInstall = useCallback(
    (integration: Integration) => {
      if (provider?.features.includes('coding-agent')) {
        queryClient.invalidateQueries({
          queryKey: makeIntegrationApiOptions({
            orgSlug: organization.slug,
            integrationSlug,
          }).queryKey,
        });
        queryClient.invalidateQueries(
          apiOptions.queryFilter(
            '/organizations/$organizationIdOrSlug/config/integrations/',
            {path: {organizationIdOrSlug: organization.slug}}
          )
        );
      }
      navigate(
        `/settings/${organization.slug}/integrations/${integration.provider.key}/${integration.id}/`
      );
    },
    [organization.slug, integrationSlug, navigate, queryClient, provider]
  );

  const {mutate: onRemove} = useMutation({
    mutationFn: (integration: OrganizationIntegration) =>
      fetchMutation({
        method: 'DELETE',
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/integrations/$integrationId/',
          {path: {organizationIdOrSlug: organization.slug, integrationId: integration.id}}
        ),
      }),
    onMutate: async integration => {
      const queryKey = makeIntegrationApiOptions({
        orgSlug: organization.slug,
        integrationSlug,
      }).queryKey;
      // Cancel in-flight refetches so they can't clobber the optimistic update.
      await queryClient.cancelQueries({queryKey});

      const previousConfigurations = queryClient.getQueryData(queryKey);

      queryClient.setQueryData(queryKey, previous => {
        const current = previous?.json;
        return {
          ...previous,
          headers: previous?.headers ?? {},
          json: (current ?? []).map((config): OrganizationIntegration =>
            config.id === integration.id
              ? {...config, organizationIntegrationStatus: 'pending_deletion'}
              : config
          ),
        };
      });

      return {previousConfigurations};
    },
    onError: (_error, _integration, context) => {
      if (context?.previousConfigurations) {
        queryClient.setQueryData(
          makeIntegrationApiOptions({orgSlug: organization.slug, integrationSlug})
            .queryKey,
          context.previousConfigurations
        );
      }
      toast.error(t('Failed to remove Integration'));
    },
    onSettled: () => {
      // Resync with the server once the delete settles.
      queryClient.invalidateQueries({
        queryKey: makeIntegrationApiOptions({orgSlug: organization.slug, integrationSlug})
          .queryKey,
      });
    },
  });

  const onDisable = useCallback((integration: OrganizationIntegration) => {
    let url: string;

    if (!integration.domainName) {
      return;
    }

    const [domainName, orgName] = integration.domainName.split('/');
    if (integration.accountType === 'User') {
      url = `https://${domainName}/settings/installations/`;
    } else {
      url = `https://${domainName}/organizations/${orgName}/settings/installations/`;
    }

    window.open(url, '_blank');
  }, []);

  const renderTopButton = useCallback(
    (disabledFromFeatures: boolean, userHasAccess: boolean) => {
      const buttonProps = {
        size: 'sm',
        priority: 'primary',
        'data-test-id': 'install-button',
        disabled: disabledFromFeatures,
      } as const;

      if (!provider) {
        return null;
      }

      return (
        <Flex gap="md">
          <IntegrationContext
            value={{
              provider,
              type: integrationType,
              installStatus: installationStatus,
              // Auto-open must wait for fresh workspaces, not consume stale cache data.
              configurations: isConfigurationsFetching ? undefined : configurations,
              analyticsParams: {
                view: 'integrations_directory_integration_detail',
                already_installed: installationStatus !== 'Not Installed',
                ...(referrer && {referrer}),
              },
            }}
          >
            <IntegrationButton
              userHasAccess={userHasAccess}
              onAddIntegration={onInstall}
              onExternalClick={() => {
                trackAnalytics('integrations.installation_start', {
                  view: 'integrations_directory_integration_detail',
                  integration: integrationSlug,
                  integration_type: integrationType,
                  is_scm: provider ? isScmProvider(provider) : false,
                  already_installed: installationStatus !== 'Not Installed',
                  organization,
                });
              }}
              buttonProps={buttonProps}
            />
          </IntegrationContext>
        </Flex>
      );
    },
    [
      provider,
      integrationType,
      installationStatus,
      onInstall,
      organization,
      integrationSlug,
      referrer,
      configurations,
      isConfigurationsFetching,
    ]
  );

  const renderConfigurations = useCallback(() => {
    if (!configurations.length || !provider) {
      return (
        <IntegrationLayout.EmptyConfigurations
          action={
            <IntegrationLayout.AddInstallButton
              featureData={featureData}
              hideButtonIfDisabled
              requiresAccess
              renderTopButton={renderTopButton}
            />
          }
        />
      );
    }

    return (
      <Fragment>
        <Panel>
          {configurations.map(integration => (
            <PanelItem key={integration.id}>
              <InstalledIntegration
                organization={organization}
                provider={provider}
                integration={integration}
                health={healthById.get(integration.id)}
                checkStatus={checkStatusById.get(integration.id)}
                onCheckAgain={checkAgain}
                onReconnectStart={refreshHealth}
                onReconnected={awaitReconnectCheck}
                onInstall={onInstall}
                onRemove={removed => {
                  cancelCheck(removed);
                  onRemove(removed);
                }}
                onDisable={onDisable}
                data-test-id={integration.id}
                trackIntegrationAnalytics={eventKey => {
                  trackAnalytics(eventKey, {
                    view: 'integrations_directory_integration_detail',
                    integration: integrationSlug,
                    integration_type: integrationType,
                    already_installed: installationStatus !== 'Not Installed',
                    organization,
                  });
                }}
                requiresUpgrade={integrationRequiresUpgrade(integration)}
              />
            </PanelItem>
          ))}
        </Panel>
      </Fragment>
    );
  }, [
    configurations,
    healthById,
    checkStatusById,
    checkAgain,
    refreshHealth,
    awaitReconnectCheck,
    cancelCheck,
    provider,
    onInstall,
    onRemove,
    onDisable,
    featureData,
    installationStatus,
    integrationSlug,
    integrationType,
    organization,
    renderTopButton,
  ]);

  const orgMutationOptions = getOrgMutationOptions(organization);

  const renderFeatures = useCallback(() => {
    const hasOrgWrite = organization.access.includes('org:write');
    const hasIntegration = configurations ? configurations.length > 0 : false;
    const isDisabled = !hasOrgWrite || !hasIntegration;

    switch (provider?.key) {
      case 'slack':
        return (
          <FieldGroup>
            <AutoSaveForm
              name="issueAlertsThreadFlag"
              schema={slackFeaturesSchema}
              initialValue={organization.issueAlertsThreadFlag}
              mutationOptions={orgMutationOptions}
            >
              {field => (
                <field.Layout.Row
                  label={t('Enable Slack threads on Issue Alerts')}
                  hintText={
                    hasIntegration
                      ? t(
                          'Allow Slack integration to post replies in threads for an Issue Alert notification.'
                        )
                      : t('You must have a Slack integration to enable this feature.')
                  }
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                    disabled={isDisabled}
                    aria-label={t('Enable Slack threads on Issue Alerts')}
                  />
                </field.Layout.Row>
              )}
            </AutoSaveForm>
            <AutoSaveForm
              name="metricAlertsThreadFlag"
              schema={slackFeaturesSchema}
              initialValue={organization.metricAlertsThreadFlag}
              mutationOptions={orgMutationOptions}
            >
              {field => (
                <field.Layout.Row
                  label={t('Enable Slack threads on Metric Alerts')}
                  hintText={
                    hasIntegration
                      ? t(
                          'Allow Slack integration to post replies in threads for an Metric Alert notification.'
                        )
                      : t('You must have a Slack integration to enable this feature.')
                  }
                >
                  <field.Switch
                    checked={field.state.value}
                    onChange={field.handleChange}
                    disabled={isDisabled}
                    aria-label={t('Enable Slack threads on Metric Alerts')}
                  />
                </field.Layout.Row>
              )}
            </AutoSaveForm>
          </FieldGroup>
        );
      default:
        return null;
    }
  }, [organization, provider, configurations, orgMutationOptions]);

  if (isInformationPending || isConfigurationsPending) {
    return (
      <Fragment>
        {navigationTabTitle}
        <LoadingIndicator />
      </Fragment>
    );
  }

  if (isNotFoundError(informationError)) {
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

  if (isInformationError || isConfigurationsError) {
    return <LoadingError message={t('There was an error loading this integration.')} />;
  }

  return (
    <SentryDocumentTitle title={integrationName}>
      <IntegrationLayout.Body
        title={tabTitles[displayedTab]}
        alert={<FirstPartyIntegrationAlert integrations={configurations} hideCTA />}
        topSection={
          <IntegrationLayout.TopSection
            featureData={featureData}
            integrationName={integrationName}
            installationStatus={installationStatus}
            integrationIcon={<PluginIcon pluginId={integrationSlug} size={50} />}
            addInstallButton={
              <IntegrationLayout.AddInstallButton
                featureData={featureData}
                hideButtonIfDisabled={false}
                requiresAccess
                renderTopButton={renderTopButton}
              />
            }
            additionalCTA={
              <FirstPartyIntegrationAdditionalCTA integrations={configurations} />
            }
          />
        }
        tabs={renderTabs()}
        content={
          displayedTab === 'overview' ? (
            <IntegrationLayout.InformationCard
              integrationSlug={integrationSlug}
              description={description}
              alerts={alerts}
              upgradeAlert={
                <Fragment>
                  {provider && (
                    <IntegrationHealthSummary
                      brokenIntegrations={configurations.filter(integration =>
                        isIntegrationBroken(integration, healthById.get(integration.id))
                      )}
                      totalCount={configurations.length}
                      onSelectConfigurations={() => onTabChange('configurations')}
                      provider={provider}
                    />
                  )}
                  {alertText && (
                    <Alert.Container>
                      <Alert
                        variant="warning"
                        trailingItems={
                          <IntegrationUpgradeButton
                            onInstall={onInstall}
                            onSelectConfigurations={() => setActiveTab('configurations')}
                            organization={organization}
                            outdatedConfigurations={outdatedConfigurations}
                            provider={provider}
                          />
                        }
                      >
                        {alertText}
                      </Alert>
                    </Alert.Container>
                  )}
                </Fragment>
              }
              featureData={featureData}
              author={author}
              resourceLinks={resourceLinks}
              permissions={null}
            />
          ) : displayedTab === 'configurations' ? (
            renderConfigurations()
          ) : (
            renderFeatures()
          )
        }
      />
    </SentryDocumentTitle>
  );
}
