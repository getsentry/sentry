import {Fragment, useMemo, useState} from 'react';
import {IconArrow} from '@sentry/icons/arrow';

import {AlertLink} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';

import {Feature} from 'sentry/components/acl/feature';
import {FeatureDisabled} from 'sentry/components/acl/featureDisabled';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import {useDataForwarders, useMutateDataForwarder} from './util/hooks';
import {SegmentSetupForm} from './util/segmentForm';
import {SplunkSetupForm} from './util/splunkForm';
import {SQSSetupForm} from './util/sqsForm';
import {
  DATA_FORWARDING_FEATURES,
  DataForwarderProviderSlug,
  ProviderLabels,
  PROVIDER_TAB_ORDER,
  type DataForwarderPayload,
} from './util/types';

export default function OrganizationDataForwardingSetup() {
  const navigate = useNavigate();
  const organization = useOrganization();
  const {
    data: dataForwarders = [],
    isPending,
    isError,
    refetch,
  } = useDataForwarders({params: {orgSlug: organization.slug}});
  const canCreateForwarder =
    dataForwarders.length < Object.values(DataForwarderProviderSlug).length;

  const disabledProviders = useMemo(
    () => new Set(dataForwarders.map(df => df.provider)),
    [dataForwarders]
  );

  const {projects} = useProjects({orgId: organization.slug});
  const [selectedProvider, setSelectedProvider] = useState<
    DataForwarderProviderSlug | undefined
  >(undefined);
  const provider =
    selectedProvider ?? PROVIDER_TAB_ORDER.find(key => !disabledProviders.has(key));
  const {mutate: createDataForwarder} = useMutateDataForwarder({
    params: {orgSlug: organization.slug},
    onSuccess: df => {
      navigate(`/settings/${organization.slug}/data-forwarding/`);
      trackAnalytics('data_forwarding.setup_complete', {
        organization,
        provider,
        are_new_projects_enrolled: df?.enrollNewProjects ?? false,
        project_count: df?.enrolledProjects?.length ?? 0,
      });
    },
  });

  return (
    <Fragment>
      <BreadcrumbTitle title={t('Data Forwarding')} />
      <SentryDocumentTitle title={t('Setup Data Forwarding')} />
      <Stack gap="lg">
        <Flex align="center" justify="between" gap="2xl">
          <Stack gap="sm">
            <Flex align="center" gap="lg">
              <Heading as="h2">{t('Setup Data Forwarding')}</Heading>
            </Flex>
            <Text variant="muted">
              {t('Configure the global settings for your data forwarder.')}
            </Text>
          </Stack>
          <LinkButton
            size="sm"
            to={`/settings/${organization.slug}/data-forwarding/`}
            icon={<IconArrow direction="left" />}
            onClick={() => {
              trackAnalytics('data_forwarding.back_button_clicked', {organization});
            }}
          >
            {t('Back')}
          </LinkButton>
        </Flex>
        <Feature
          features={DATA_FORWARDING_FEATURES}
          overrideName="feature-disabled:data-forwarding"
        >
          {({hasFeature, features}) => {
            if (isPending) {
              return <LoadingIndicator />;
            }
            if (isError) {
              return (
                <LoadingError
                  message={t('Failed to load data forwarders')}
                  onRetry={() => refetch()}
                />
              );
            }
            return (
              <Fragment>
                {!canCreateForwarder && (
                  <AlertLink
                    variant="warning"
                    to={`/settings/${organization.slug}/data-forwarding/`}
                  >
                    {t(
                      'Cannot create any more forwarders, manage your existing ones instead.'
                    )}
                  </AlertLink>
                )}
                {!hasFeature && (
                  <FeatureDisabled
                    alert
                    featureName={t('Data Forwarding')}
                    features={features}
                  />
                )}
                <Tabs
                  aria-label={t('Data forwarding provider')}
                  value={provider ?? PROVIDER_TAB_ORDER[0]}
                  onChange={setSelectedProvider}
                >
                  {({TabList}) => (
                    <TabList variant="floating">
                      {PROVIDER_TAB_ORDER.map(key => (
                        <TabList.Item
                          key={key}
                          textValue={ProviderLabels[key]}
                          disabled={disabledProviders.has(key) || !hasFeature}
                          tooltip={
                            disabledProviders.has(key)
                              ? {
                                  title: t(
                                    'Only one configuration is allowed per provider.'
                                  ),
                                }
                              : undefined
                          }
                        >
                          <Flex align="center" gap="sm">
                            <PluginIcon pluginId={key} />
                            <Text bold>{ProviderLabels[key]}</Text>
                          </Flex>
                        </TabList.Item>
                      ))}
                    </TabList>
                  )}
                </Tabs>
                {provider && (
                  <ProviderSetupForm
                    key={provider}
                    provider={provider}
                    projects={projects}
                    disabled={!canCreateForwarder || !hasFeature}
                    onCreate={createDataForwarder}
                  />
                )}
              </Fragment>
            );
          }}
        </Feature>
      </Stack>
    </Fragment>
  );
}

function ProviderSetupForm({
  provider,
  projects,
  disabled,
  onCreate,
}: {
  disabled: boolean;
  onCreate: (data: DataForwarderPayload) => void;
  projects: Project[];
  provider: DataForwarderProviderSlug;
}) {
  if (provider === DataForwarderProviderSlug.SQS) {
    return <SQSSetupForm projects={projects} disabled={disabled} onSubmit={onCreate} />;
  }
  if (provider === DataForwarderProviderSlug.SEGMENT) {
    return (
      <SegmentSetupForm projects={projects} disabled={disabled} onSubmit={onCreate} />
    );
  }
  return <SplunkSetupForm projects={projects} disabled={disabled} onSubmit={onCreate} />;
}
