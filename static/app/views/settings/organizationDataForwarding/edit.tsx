import {Fragment, useMemo} from 'react';
import {useNavigate} from 'react-router';
import {IconArrow} from '@sentry/icons/arrow';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {FieldGroup} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Tabs} from '@sentry/scraps/tabs';
import {Heading, Text} from '@sentry/scraps/text';

import {Access} from 'sentry/components/acl/access';
import {Feature} from 'sentry/components/acl/feature';
import {FeatureDisabled} from 'sentry/components/acl/featureDisabled';
import {NotFound} from 'sentry/components/errors/notFound';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {PluginIcon} from 'sentry/icons/pluginIcon';
import {t} from 'sentry/locale';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';

import {ProjectOverrideForm} from './components/projectOverrideForm';
import {useDataForwarders, useMutateDataForwarder} from './util/hooks';
import {SegmentEditForm} from './util/segmentForm';
import {SplunkEditForm} from './util/splunkForm';
import {SQSEditForm} from './util/sqsForm';
import {
  DATA_FORWARDING_FEATURES,
  DataForwarderProviderSlug,
  ProviderLabels,
  PROVIDER_TAB_ORDER,
  type DataForwarder,
  type DataForwarderPayload,
} from './util/types';

export default function OrganizationDataForwardingEditWrapper() {
  const organization = useOrganization();
  const {dataForwarderId} = useParams();
  const {data: dataForwarders, isLoading} = useDataForwarders({
    params: {orgSlug: organization.slug},
  });
  const dataForwarder = dataForwarders?.find(df => df.id === dataForwarderId);

  if (isLoading) {
    return (
      <Fragment>
        <BreadcrumbTitle title={t('Data Forwarding')} />
        <LoadingIndicator />
      </Fragment>
    );
  }

  if (!dataForwarder) {
    return (
      <Fragment>
        <BreadcrumbTitle title={t('Data Forwarding')} />
        <NotFound
          returnTo={{
            label: t('Return to data forwarding'),
            to: `/settings/${organization.slug}/data-forwarding/`,
          }}
        />
      </Fragment>
    );
  }

  return <OrganizationDataForwardingEdit dataForwarder={dataForwarder} />;
}

function OrganizationDataForwardingEdit({dataForwarder}: {dataForwarder: DataForwarder}) {
  const {provider} = dataForwarder;
  const organization = useOrganization();
  const {projects} = useProjects({orgId: organization.slug});
  const projectMap = useMemo(() => {
    return new Map(projects.map(p => [p.id, p]));
  }, [projects]);

  return (
    <Fragment>
      <BreadcrumbTitle title={t('Data Forwarding')} />
      <SentryDocumentTitle
        title={t('Edit your %s forwarder', ProviderLabels[provider])}
      />
      <Stack gap="lg">
        <Flex align="center" justify="between" gap="2xl">
          <Stack gap="sm">
            <Flex align="center" gap="lg">
              <Heading as="h2">{t('Edit your forwarder')}</Heading>
            </Flex>
            <Text variant="muted">
              {t(
                'Modify the configuration for your %s forwarder.',
                ProviderLabels[provider]
              )}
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
          {({hasFeature, features}) => (
            <Fragment>
              {!hasFeature && (
                <FeatureDisabled
                  alert
                  featureName={t('Data Forwarding')}
                  features={features}
                  message={t(
                    'This feature is currently disabled, data will not be forwarded.'
                  )}
                />
              )}
              <Tabs
                aria-label={t('Data forwarding provider')}
                onChange={() => {}}
                value={dataForwarder.provider}
              >
                {({TabList}) => (
                  <TabList variant="floating">
                    {PROVIDER_TAB_ORDER.map(key => (
                      <TabList.Item
                        key={key}
                        disabled={key !== provider || !hasFeature}
                        tooltip={
                          key === provider
                            ? undefined
                            : {
                                title: t(
                                  'Cannot update provider after setup, create a new forwarder instead.'
                                ),
                              }
                        }
                      >
                        <Flex align="center" gap="sm">
                          <PluginIcon pluginId={key} />
                          <b>{ProviderLabels[key]}</b>
                        </Flex>
                      </TabList.Item>
                    ))}
                  </TabList>
                )}
              </Tabs>
              <Access access={['org:write']}>
                {({hasAccess}) =>
                  hasAccess ? (
                    <ProviderEditForm
                      dataForwarder={dataForwarder}
                      projects={projects}
                      disabled={!hasFeature}
                    />
                  ) : (
                    <Alert
                      variant="warning"
                      expand={t(
                        'If you manage projects that are opted into this data forwarder, you can set their overrides below. For all non-overridden fields, the default configuration will be applied. To opt-in more projects, or modify the global default configuration, contact your Sentry organization owner, manager or admin.'
                      )}
                    >
                      {t(
                        'Only organization owners, managers or admins can edit the global data forwarding configuration.'
                      )}
                    </Alert>
                  )
                }
              </Access>
              {dataForwarder.enrolledProjects.length > 0 ? (
                <FieldGroup title={t('Project Overrides')}>
                  <Access access={['org:write']}>
                    {({hasAccess}) =>
                      hasAccess ? null : (
                        <Alert
                          variant="muted"
                          system
                          expand={t(
                            "Only projects that have been opted in to this data forwarder AND that you have access to manage, will appear here. To opt in more of your projects, you'll need to contact an owner, manager or admin for your Sentry organization."
                          )}
                        >
                          {t(
                            'You have limited access to project overrides for this data forwarder.'
                          )}
                          <br />
                        </Alert>
                      )
                    }
                  </Access>
                  {dataForwarder.enrolledProjects.map(enrolledProject => {
                    return (
                      <Access
                        key={enrolledProject.id}
                        access={['project:write']}
                        project={projectMap.get(`${enrolledProject.id}`)}
                      >
                        <ProjectOverrideForm
                          project={enrolledProject}
                          dataForwarder={dataForwarder}
                          disabled={!hasFeature}
                        />
                      </Access>
                    );
                  })}
                </FieldGroup>
              ) : (
                <Alert variant="muted">
                  {t('This data forwarder is not connected to any projects yet.')}
                </Alert>
              )}
            </Fragment>
          )}
        </Feature>
      </Stack>
    </Fragment>
  );
}

function ProviderEditForm({
  dataForwarder,
  projects,
  disabled,
}: {
  dataForwarder: DataForwarder;
  disabled: boolean;
  projects: Project[];
}) {
  const {provider} = dataForwarder;
  const navigate = useNavigate();
  const organization = useOrganization();
  const {mutate: updateDataForwarder} = useMutateDataForwarder({
    params: {orgSlug: organization.slug, dataForwarderId: dataForwarder.id},
    onSuccess: df => {
      navigate(`/settings/${organization.slug}/data-forwarding/`);
      trackAnalytics('data_forwarding.edit_complete', {
        organization,
        provider,
        are_new_projects_enrolled: df?.enrollNewProjects ?? false,
        new_project_count: df?.enrolledProjects?.length ?? 0,
        old_project_count: dataForwarder.enrolledProjects.length,
      });
    },
  });

  const handleSubmit = (payload: DataForwarderPayload) => updateDataForwarder(payload);

  switch (provider) {
    case DataForwarderProviderSlug.SQS:
      return (
        <SQSEditForm
          dataForwarder={dataForwarder}
          projects={projects}
          disabled={disabled}
          onSubmit={handleSubmit}
        />
      );
    case DataForwarderProviderSlug.SEGMENT:
      return (
        <SegmentEditForm
          dataForwarder={dataForwarder}
          projects={projects}
          disabled={disabled}
          onSubmit={handleSubmit}
        />
      );
    case DataForwarderProviderSlug.SPLUNK:
      return (
        <SplunkEditForm
          dataForwarder={dataForwarder}
          projects={projects}
          disabled={disabled}
          onSubmit={handleSubmit}
        />
      );
    default:
      return null;
  }
}
