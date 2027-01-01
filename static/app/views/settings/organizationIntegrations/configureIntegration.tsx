import {Fragment, lazy, useEffect, useState} from 'react';
import {useNavigate} from 'react-router';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconArrow} from '@sentry/icons/arrow';
import * as Sentry from '@sentry/react';
import {
  mutationOptions,
  type QueryClient,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {parseAsString, useQueryStates} from 'nuqs';

import {Alert} from '@sentry/scraps/alert';
import {Button, LinkButton} from '@sentry/scraps/button';
import {FieldGroup} from '@sentry/scraps/form';
import {Container, Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {singleLineRenderer} from '@sentry/scraps/markdown';
import {Tabs} from '@sentry/scraps/tabs';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {BackendJsonAutoSaveForm} from 'sentry/components/backendJsonFormAdapter/backendJsonAutoSaveForm';
import type {FieldValue} from 'sentry/components/backendJsonFormAdapter/types';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {List} from 'sentry/components/list';
import {ListItem} from 'sentry/components/list/listItem';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {openPipelineModal} from 'sentry/components/pipeline/modal';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t} from 'sentry/locale';
import type {
  Integration,
  IntegrationProvider,
  OrganizationIntegration,
} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useAddIntegration} from 'sentry/utils/integrations/useAddIntegration';
import {canManageIntegrations, getReconnectLabel} from 'sentry/utils/integrationUtil';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {buildGcpVerifyPayload} from 'sentry/utils/seer/gcpConnection';
import {unreachable} from 'sentry/utils/unreachable';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {SettingsPageHeader} from 'sentry/views/settings/components/settingsPageHeader';

import {AwsConnectionSettings} from './awsConnectionSettings';
import {GcpConnectionStatus} from './gcpConnectionStatus';
import {GrafanaIntegrationForm} from './grafanaIntegrationForm';
import {IntegrationAlertRules} from './integrationAlertRules';
import {IntegrationExternalTeamMappings} from './integrationExternalTeamMappings';
import {IntegrationExternalUserMappings} from './integrationExternalUserMappings';
import {IntegrationIcon} from './integrationIcon';
import {IntegrationServerlessFunctions} from './integrationServerlessFunctions';

const LazyVercelIntegrationForm = lazy(() =>
  import('./vercelIntegrationForm').then(module => ({
    default: module.VercelIntegrationForm,
  }))
);

type Tab = 'settings' | 'userMappings' | 'teamMappings';

function organizationIntegrationApiOptions({
  organizationSlug,
  integrationId,
}: {
  integrationId: string;
  organizationSlug: string;
}) {
  return apiOptions.as<OrganizationIntegration>()(
    '/organizations/$organizationIdOrSlug/integrations/$integrationId/',
    {path: {organizationIdOrSlug: organizationSlug, integrationId}, staleTime: 0}
  );
}

function organizationIntegrationsApiOptions({
  organizationSlug,
  providerKey,
}: {
  organizationSlug: string;
  providerKey: string;
}) {
  return apiOptions.as<Integration[]>()(
    '/organizations/$organizationIdOrSlug/integrations/',
    {
      path: {organizationIdOrSlug: organizationSlug},
      query: {provider_key: providerKey, includeConfig: 0},
      staleTime: 0,
    }
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function withJiraStatusMappingRemovals(
  data: Record<string, unknown>,
  previousMappings: unknown
): Record<string, unknown> {
  if (!Object.hasOwn(data, 'sync_status_forward')) {
    return data;
  }

  const submittedMappings = data.sync_status_forward;
  if (!isRecord(submittedMappings) || !isRecord(previousMappings)) {
    return data;
  }

  const removedMappings = Object.fromEntries(
    Object.keys(previousMappings)
      .filter(key => !Object.hasOwn(submittedMappings, key))
      .map(key => [key, null])
  );

  return {...data, sync_status_forward: {...submittedMappings, ...removedMappings}};
}

function IntegrationAction({
  integration,
  onUpdateIntegration,
  organization,
  provider,
}: {
  integration: Integration;
  onUpdateIntegration: () => void;
  organization: Organization;
  provider: IntegrationProvider;
}) {
  const {startFlow} = useAddIntegration();

  const reconnectLabel = getReconnectLabel(provider.key);
  if (reconnectLabel) {
    return (
      <Button
        onClick={() =>
          startFlow({
            provider,
            organization,
            // The default toast says the integration was "added", but this
            // flow refreshes an existing organization connection.
            suppressSuccessMessage: true,
            onInstall: () => {
              toast.success(t('%s reconnected', provider.name));
              onUpdateIntegration();
            },
          })
        }
        disabled={!canManageIntegrations(organization)}
        size="sm"
      >
        {reconnectLabel}
      </Button>
    );
  }

  if (provider.key === 'pagerduty') {
    return (
      <PagerdutyAddServicesButton
        provider={provider}
        onInstall={onUpdateIntegration}
        organization={organization}
      />
    );
  }

  if (provider.key === 'discord') {
    return (
      <LinkButton
        aria-label={t('Open this server in the Discord app')}
        size="sm"
        href={`https://discord.com/channels/${integration.externalId}`}
      >
        {t('Open in Discord')}
      </LinkButton>
    );
  }

  return null;
}

function IntegrationMainTab({
  gcpVerificationError,
  integration,
  integrationId,
  isVerifyingGcp,
  onGcpVerificationErrorChange,
  onGcpVerificationStateChange,
  organization,
  provider,
  queryClient,
}: {
  gcpVerificationError: boolean;
  integration: OrganizationIntegration;
  integrationId: string;
  isVerifyingGcp: boolean;
  onGcpVerificationErrorChange: (value: boolean) => void;
  onGcpVerificationStateChange: (value: boolean) => void;
  organization: Organization;
  provider: IntegrationProvider;
  queryClient: QueryClient;
}) {
  const instructions =
    integration.dynamicDisplayInformation?.configure_integration?.instructions;
  const externalUrl = getIntegrationExternalUrl(integration);
  const hasVercelProjectMappings =
    provider.key === 'vercel' &&
    integration.configOrganization?.some(field => field.name === 'project_mappings');
  const usesExplicitMappingRemovals = provider.key === 'jira';
  const canEditSettings = canManageIntegrations(organization);
  const hasSettings =
    !hasVercelProjectMappings &&
    (externalUrl || (integration.configOrganization?.length ?? 0) > 0);

  const integrationEndpoint = getApiUrl(
    '/organizations/$organizationIdOrSlug/integrations/$integrationId/',
    {path: {organizationIdOrSlug: organization.slug, integrationId: integration.id}}
  );

  const integrationQueryOptions = organizationIntegrationApiOptions({
    organizationSlug: organization.slug,
    integrationId,
  });

  const verifyGcpConnection = async () => {
    const savedConfig = queryClient.getQueryData(integrationQueryOptions.queryKey)?.json
      .configData;
    const payload = buildGcpVerifyPayload(savedConfig);
    if (!payload) {
      return;
    }

    await fetchMutation({
      method: 'POST',
      url: getApiUrl(
        '/organizations/$organizationIdOrSlug/monitoring-providers/gcp/verify-connection/',
        {path: {organizationIdOrSlug: organization.slug}}
      ),
      data: payload,
    });
  };

  const integrationMutationOptions = mutationOptions({
    mutationFn: (data: Record<string, unknown>) => {
      let requestData = data;
      if (usesExplicitMappingRemovals) {
        requestData = withJiraStatusMappingRemovals(
          data,
          integration.configData?.sync_status_forward
        );
      }

      return fetchMutation({method: 'POST', url: integrationEndpoint, data: requestData});
    },
    onSuccess: async () => {
      const verifiesConnection = provider.key === 'gcp';
      if (verifiesConnection) {
        onGcpVerificationErrorChange(false);
        onGcpVerificationStateChange(true);
      }

      // oxlint-disable-next-line react/todo
      try {
        // it's important that we keep the mutation pending while the refetch is happening by awaiting it.
        // Otherwise, clicking toggles again while the invalidation is running won't do anything because they still see old defaultValues.
        // this makes the mutations seem to run longer than before. We could do optimistic updates here too, but I'm not sure it's worth the added complexity.
        await queryClient.invalidateQueries(integrationQueryOptions);

        if (verifiesConnection) {
          try {
            await verifyGcpConnection();
            await queryClient.invalidateQueries(integrationQueryOptions);
          } catch (error) {
            // The save itself succeeded; the connection stays recorded as unverified
            // and the customer can re-test, so don't report this as a failed save.
            Sentry.captureException(error);
            onGcpVerificationErrorChange(true);
          }
        }
      } finally {
        if (verifiesConnection) {
          onGcpVerificationStateChange(false);
        }
      }
    },
  });

  return (
    <Fragment>
      {provider.key === 'gcp' && (
        <GcpConnectionStatus
          configData={integration.configData}
          organization={organization}
          isVerifying={isVerifyingGcp}
          verificationError={gcpVerificationError}
          onVerificationStarted={() => onGcpVerificationErrorChange(false)}
          onRetested={() => queryClient.invalidateQueries(integrationQueryOptions)}
        />
      )}

      {hasVercelProjectMappings && (
        <LazyLoad
          key={integration.id}
          LazyComponent={LazyVercelIntegrationForm}
          integration={integration}
          mutationOptions={integrationMutationOptions}
        />
      )}

      {hasSettings && (
        <FieldGroup
          title={
            integration.provider.aspects.configure_integration?.title ||
            t('Organization Integration Settings')
          }
        >
          {externalUrl && (
            <Flex gap="xl" align="center" justify="between">
              <Container width="50%">
                <Text>{t('Integration URL')}</Text>
              </Container>
              <Container flexGrow={1}>
                <ExternalLink href={externalUrl}>{integration.domainName}</ExternalLink>
              </Container>
            </Flex>
          )}
          {provider.key === 'aws' ? (
            <AwsConnectionSettings
              key={integration.id}
              integration={integration}
              organizationSlug={organization.slug}
              endpoint={integrationEndpoint}
              onUpdated={() => queryClient.invalidateQueries(integrationQueryOptions)}
            />
          ) : provider.key === 'custom-mcp' ? (
            <Flex align="center" justify="between" gap="md">
              <Text>
                {typeof integration.configData?.url === 'string'
                  ? integration.configData.url
                  : ''}
              </Text>
              <Button
                onClick={() =>
                  openPipelineModal({
                    type: 'integration',
                    provider: 'custom-mcp',
                    initialData: {integrationId: integration.id},
                    title: t('Edit MCP server'),
                    onComplete: () =>
                      queryClient.invalidateQueries(integrationQueryOptions),
                  })
                }
              >
                {t('Edit and retest')}
              </Button>
            </Flex>
          ) : provider.key === 'grafana' ? (
            <GrafanaIntegrationForm
              key={integration.id}
              initialUrl={
                typeof integration.configData?.url === 'string'
                  ? integration.configData.url
                  : ''
              }
              mutationOptions={integrationMutationOptions}
            />
          ) : (
            integration.configOrganization?.map(fieldConfig => (
              <BackendJsonAutoSaveForm
                key={fieldConfig.name}
                field={
                  canEditSettings
                    ? fieldConfig
                    : {
                        ...fieldConfig,
                        disabled: true,
                        disabledReason: t(
                          'You must be an organization owner, manager or admin to change these settings.'
                        ),
                      }
                }
                initialValue={
                  integration.configData?.[fieldConfig.name] as FieldValue<
                    typeof fieldConfig
                  >
                }
                mutationOptions={integrationMutationOptions}
              />
            ))
          )}
        </FieldGroup>
      )}

      {instructions && instructions.length > 0 && (
        <Alert.Container>
          <Alert variant="info" showIcon={false}>
            {instructions.length === 1 ? (
              <span
                dangerouslySetInnerHTML={{__html: singleLineRenderer(instructions[0]!)}}
              />
            ) : (
              <List symbol={<IconArrow size="xs" direction="right" />}>
                {instructions.map((instruction, i) => (
                  <ListItem key={i}>
                    <span
                      dangerouslySetInnerHTML={{__html: singleLineRenderer(instruction)}}
                    />
                  </ListItem>
                )) ?? null}
              </List>
            )}
          </Alert>
        </Alert.Container>
      )}

      {provider.features.includes('alert-rule') && <IntegrationAlertRules />}

      {provider.features.includes('serverless') && (
        <IntegrationServerlessFunctions integration={integration} />
      )}
    </Fragment>
  );
}

function IntegrationTabContent({
  integration,
  mainTab,
  tab,
}: {
  integration: OrganizationIntegration;
  mainTab: React.ReactNode;
  tab: Tab;
}) {
  switch (tab) {
    case 'settings':
      return mainTab;
    case 'userMappings':
      return <IntegrationExternalUserMappings integration={integration} />;
    case 'teamMappings':
      return <IntegrationExternalTeamMappings integration={integration} />;
    default:
      unreachable(tab);
      return mainTab;
  }
}

export default function ConfigureIntegration() {
  const navigate = useNavigate();
  const [{tab: tabParam}, setQueryParams] = useQueryStates({
    tab: parseAsString,
    cursor: parseAsString,
  });
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const {integrationId, providerKey} = useParams<{
    integrationId: string;
    providerKey: string;
  }>();
  const {
    data: config = {providers: []},
    isPending: isLoadingConfig,
    isError: isErrorConfig,
    refetch: refetchConfig,
  } = useQuery(
    apiOptions.as<{providers: IntegrationProvider[]}>()(
      '/organizations/$organizationIdOrSlug/config/integrations/',
      {path: {organizationIdOrSlug: organization.slug}, staleTime: 0}
    )
  );
  const {
    data: integration,
    isPending: isLoadingIntegration,
    isError: isErrorIntegration,
    isPlaceholderData,
    refetch: refetchIntegration,
  } = useQuery({
    ...organizationIntegrationApiOptions({
      organizationSlug: organization.slug,
      integrationId,
    }),
    placeholderData: () => {
      const listData = queryClient.getQueryData(
        organizationIntegrationsApiOptions({
          organizationSlug: organization.slug,
          providerKey,
        }).queryKey
      );
      const cachedIntegration = listData?.json.find(item => item.id === integrationId);

      // The summary only supplies the breadcrumb while the full configuration loads.
      return cachedIntegration
        ? {
            json: {
              ...cachedIntegration,
              configData: null,
              configOrganization: [],
              organizationId: Number(organization.id),
              externalId: cachedIntegration.externalId ?? '',
            },
            headers: {},
          }
        : undefined;
    },
  });

  const provider = config.providers.find(p => p.key === integration?.provider.key);
  const {projects} = useProjects();

  const [isVerifyingGcp, setIsVerifyingGcp] = useState(false);
  const [gcpVerificationError, setGcpVerificationError] = useState(false);

  useRouteAnalyticsEventNames(
    'integrations.details_viewed',
    'Integrations: Details Viewed'
  );
  useRouteAnalyticsParams(
    provider ? {integration: provider.key, integration_type: 'first_party'} : {}
  );

  useEffect(() => {
    refetchIntegration();
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [projects, refetchIntegration]);

  useEffect(() => {
    // This page should not be accessible by members (unless its github or gitlab)
    const allowMemberConfiguration = ['github', 'gitlab'].includes(providerKey);
    if (
      !allowMemberConfiguration &&
      !organization.access.includes('org:integrations') &&
      !isActiveSuperuser()
    ) {
      navigate(
        normalizeUrl(`/settings/${organization.slug}/integrations/${providerKey}/`)
      );
    }
  }, [navigate, organization, providerKey]);

  if (isErrorConfig || isErrorIntegration) {
    return <LoadingError />;
  }

  if (isLoadingConfig || isLoadingIntegration || isPlaceholderData) {
    return (
      <Fragment>
        {integration && <IntegrationNavigationHeader integration={integration} />}
        <LoadingIndicator />
      </Fragment>
    );
  }

  if (!provider || !integration) {
    return null;
  }

  // Determines whether there is anything to show in the Settings tab.
  // When empty and no other tabs exist, the settings content renders directly.
  const settingsInstructions =
    integration.dynamicDisplayInformation?.configure_integration?.instructions;
  const hasSettingsTabContent =
    Boolean(getIntegrationExternalUrl(integration)) ||
    (integration.configOrganization?.length ?? 0) > 0 ||
    (settingsInstructions?.length ?? 0) > 0 ||
    provider.features.includes('alert-rule') ||
    provider.features.includes('serverless');

  const hasCodeOwners =
    provider.features.includes('codeowners') &&
    organization.features.includes('integrations-codeowners');
  const hasUserMapping = provider.features.includes('user-mapping');

  const codeOwnerTabs: Array<[Tab, string]> = hasCodeOwners
    ? [
        ['userMappings', t('User Mappings')],
        ['teamMappings', t('Team Mappings')],
      ]
    : [];

  // User mappings are mutually exclusive with code owners, so only render
  // the main settings tab and user mappings.
  const userMappingTabs: Array<[Tab, string]> = hasUserMapping
    ? [['userMappings', t('User Mappings')]]
    : [];

  // The Settings tab only appears alongside other tabs and only when there
  // is settings content. When no tabs remain, the settings content renders
  // directly without a tab list.
  const mappingTabs = [...codeOwnerTabs, ...userMappingTabs];
  const allTabs: Array<[Tab, string]> =
    hasSettingsTabContent && mappingTabs.length > 0
      ? [['settings', t('Settings')], ...mappingTabs]
      : mappingTabs;

  const tab =
    allTabs.find(([key]) => key === tabParam)?.[0] ?? allTabs[0]?.[0] ?? 'settings';

  const onTabChange = (value: Tab) => {
    // XXX: Omit the cursor to prevent paginating the next tab's queries.
    setQueryParams({tab: value, cursor: null}, {history: 'push'});
  };

  /**
   * Refetch everything, this could be improved to reload only the right thing
   */
  const onUpdateIntegration = () => {
    queryClient.removeQueries(
      apiOptions.queryFilter(
        '/organizations/$organizationIdOrSlug/config/integrations/',
        {path: {organizationIdOrSlug: organization.slug}}
      )
    );
    refetchConfig();

    queryClient.removeQueries(
      organizationIntegrationApiOptions({
        organizationSlug: organization.slug,
        integrationId,
      })
    );
    refetchIntegration();
  };

  const mainTab = (
    <IntegrationMainTab
      gcpVerificationError={gcpVerificationError}
      integration={integration}
      integrationId={integrationId}
      isVerifyingGcp={isVerifyingGcp}
      onGcpVerificationErrorChange={setGcpVerificationError}
      onGcpVerificationStateChange={setIsVerifyingGcp}
      organization={organization}
      provider={provider}
      queryClient={queryClient}
    />
  );

  return (
    <Fragment>
      <IntegrationNavigationHeader
        integration={integration}
        action={
          <IntegrationAction
            integration={integration}
            onUpdateIntegration={onUpdateIntegration}
            organization={organization}
            provider={provider}
          />
        }
      />
      {allTabs.length > 1 && (
        <TabsContainer>
          <Tabs aria-label={t('Integration settings')} value={tab} onChange={onTabChange}>
            {({TabList}) => (
              <TabList>
                {allTabs.map(tabTuple => (
                  <TabList.Item key={tabTuple[0]}>{tabTuple[1]}</TabList.Item>
                ))}
              </TabList>
            )}
          </Tabs>
        </TabsContainer>
      )}
      <IntegrationTabContent integration={integration} mainTab={mainTab} tab={tab} />
    </Fragment>
  );
}

function IntegrationNavigationHeader({
  integration,
  action,
}: {
  integration: Integration;
  action?: React.ReactNode;
}) {
  const organization = useOrganization();
  const {providerKey} = useParams<{providerKey: string}>();
  const configurationsHref = {
    pathname: `/settings/${organization.slug}/integrations/${providerKey}/`,
    search: qs.stringifySearch({tab: 'configurations'}),
  };

  return (
    <Fragment>
      <SentryDocumentTitle title={integration.provider.name} />
      <SettingsPageHeader
        breadcrumbs={[{type: 'link', label: t('Configurations'), to: configurationsHref}]}
        title={{
          type: 'page-title',
          label: integration.name,
          leadingGraphic: <IntegrationIcon size={16} integration={integration} />,
        }}
        action={action}
      />
    </Fragment>
  );
}

function getIntegrationExternalUrl(integration: Integration): string | null {
  const {domainName} = integration;
  if (!domainName) {
    return null;
  }

  if (/^https?:\/\//i.test(domainName)) {
    return domainName;
  }

  if (integration.provider.key === 'pagerduty') {
    return null;
  }

  return `https://${domainName}`;
}

function PagerdutyAddServicesButton({
  provider,
  onInstall,
  organization,
}: {
  onInstall: () => void;
  organization: Organization;
  provider: IntegrationProvider;
}) {
  const {startFlow} = useAddIntegration();

  return (
    <Button
      variant="primary"
      size="sm"
      icon={<IconAdd />}
      onClick={() => startFlow({provider, onInstall, organization})}
    >
      {t('Add Services')}
    </Button>
  );
}

const TabsContainer = styled('div')`
  margin-bottom: ${p => p.theme.space.xl};
`;
