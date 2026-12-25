import {Fragment, useState} from 'react';
import {
  mutationOptions,
  skipToken,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';
import {z} from 'zod';

import {Alert} from '@sentry/scraps/alert';
import {LinkButton} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {AutoSaveForm, FieldGroup} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Text} from '@sentry/scraps/text';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {EmptyMessage} from 'sentry/components/emptyMessage';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import type {
  Integration,
  OrganizationIntegration,
  SlackDefaultChannel,
} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getPaginationProps} from 'sentry/utils/pagination';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';

type ProjectDefaultChannel = SlackDefaultChannel & {projectId: string};

type ChannelListResponse = {results: Array<{display: string; id: string}>};

type ChannelOption = {label: string; value: string};

const schema = z.object({channelId: z.string().nullable()});

function DefaultChannelField({
  channel,
  channelOptions,
  disabled,
  hintText,
  label,
  onSave,
  placeholder,
}: {
  channel: SlackDefaultChannel | null | undefined;
  channelOptions: ChannelOption[];
  disabled: string | false;
  label: React.ReactNode;
  onSave: (channelId: string | null) => Promise<unknown>;
  hintText?: string;
  placeholder?: string;
}) {
  // The channel list can miss the saved channel, such as a private one Sentry isn't in.
  const options =
    channel && !channelOptions.some(option => option.value === channel.channelId)
      ? [{value: channel.channelId, label: `#${channel.channelName}`}, ...channelOptions]
      : channelOptions;

  return (
    <AutoSaveForm
      name="channelId"
      schema={schema}
      initialValue={channel?.channelId ?? null}
      mutationOptions={mutationOptions({
        mutationFn: ({channelId}: z.infer<typeof schema>) => onSave(channelId),
      })}
    >
      {field => (
        <field.Layout.Row label={label} hintText={hintText}>
          <field.Select
            clearable
            options={options}
            placeholder={placeholder ?? t('Choose a channel')}
            value={field.state.value}
            onChange={field.handleChange}
            disabled={disabled}
          />
        </field.Layout.Row>
      )}
    </AutoSaveForm>
  );
}

/**
 * The organization's default Slack channel and its project overrides. One Slack workspace holds
 * all of them, so the settings are read-only on any other workspace.
 */
export function SlackDefaultChannels({
  integration,
}: {
  integration: OrganizationIntegration;
}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const {projects} = useProjects();
  const [cursor] = useQueryState('cursor', parseAsString);
  const [selectedProjectIds, setSelectedProjectIds] = useState<string[]>([]);

  const overridesQuery = useQuery({
    ...apiOptions.as<ProjectDefaultChannel[]>()(
      '/organizations/$organizationIdOrSlug/slack-default-channels/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {cursor: cursor ?? undefined, per_page: 25},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
  });
  const selectedOverridesQuery = useQuery(
    apiOptions.as<ProjectDefaultChannel[]>()(
      '/organizations/$organizationIdOrSlug/slack-default-channels/',
      {
        path: selectedProjectIds.length
          ? {organizationIdOrSlug: organization.slug}
          : skipToken,
        query: {project: selectedProjectIds, per_page: 100},
        staleTime: 0,
      }
    )
  );
  const {data: channels} = useQuery(
    apiOptions.as<ChannelListResponse>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {
        path: {organizationIdOrSlug: organization.slug, integrationId: integration.id},
        staleTime: 60_000,
      }
    )
  );
  const {data: slackIntegrations} = useQuery(
    apiOptions.as<Integration[]>()('/organizations/$organizationIdOrSlug/integrations/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {provider_key: integration.provider.key, includeConfig: 0},
      staleTime: 60_000,
    })
  );

  if (overridesQuery.isPending) {
    return <LoadingIndicator />;
  }
  if (overridesQuery.isError) {
    return <LoadingError onRetry={overridesQuery.refetch} />;
  }

  const overrides = overridesQuery.data.json;
  // The backend keeps every default channel in one workspace.
  const ownerIntegrationId =
    organization.defaultSlackChannel?.integrationId ?? overrides[0]?.integrationId;
  const ownerIntegration =
    ownerIntegrationId && ownerIntegrationId !== integration.id
      ? (slackIntegrations?.find(item => item.id === ownerIntegrationId) ?? {
          id: ownerIntegrationId,
          name: t('another workspace'),
        })
      : null;
  const disabled = ownerIntegration
    ? t('Default channels are set in %s.', ownerIntegration.name)
    : false;

  const channelOptions = (channels?.results ?? []).map(channel => ({
    value: channel.id,
    label: channel.display,
  }));
  const toDefaultChannel = (channelId: string | null) =>
    channelId ? {integrationId: integration.id, channelId} : null;
  const saveOrganization = (channelId: string | null) =>
    fetchMutation<Organization>({
      method: 'PUT',
      url: getApiUrl('/organizations/$organizationIdOrSlug/', {
        path: {organizationIdOrSlug: organization.slug},
      }),
      data: {defaultSlackChannel: toDefaultChannel(channelId)},
    }).then(updateOrganization);
  const saveProject = (project: Project, channelId: string | null) =>
    fetchMutation({
      method: 'PUT',
      url: getApiUrl('/projects/$organizationIdOrSlug/$projectIdOrSlug/', {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
      }),
      data: {defaultSlackChannel: toDefaultChannel(channelId)},
    }).then(() =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/slack-default-channels/',
          {path: {organizationIdOrSlug: organization.slug}}
        )
      )
    );

  const organizationChannelName = organization.defaultSlackChannel?.channelName;
  const rows = selectedProjectIds.length
    ? selectedProjectIds.map(projectId => ({
        projectId,
        channel: selectedOverridesQuery.data?.find(item => item.projectId === projectId),
      }))
    : overrides.map(channel => ({projectId: channel.projectId, channel}));

  return (
    <Fragment>
      {ownerIntegration && (
        <Alert.Container>
          <Alert
            variant="warning"
            trailingItems={
              <LinkButton
                size="xs"
                to={`/settings/${organization.slug}/integrations/${integration.provider.key}/${ownerIntegration.id}/`}
              >
                {t('Open %s', ownerIntegration.name)}
              </LinkButton>
            }
          >
            {tct(
              'Default channels for this organization are set in [workspace]. Only one Slack workspace can hold them. To use this workspace instead, remove the default channels from [workspace] first.',
              {workspace: <Text bold>{ownerIntegration.name}</Text>}
            )}
          </Alert>
        </Alert.Container>
      )}

      <FieldGroup title={t('Default Channels')}>
        <DefaultChannelField
          label={t('Organization Default')}
          hintText={t(
            'Where Sentry posts in Slack when a project has no channel of its own.'
          )}
          channel={organization.defaultSlackChannel}
          channelOptions={channelOptions}
          disabled={disabled}
          onSave={saveOrganization}
        />
      </FieldGroup>

      <FieldGroup
        hasButtons
        title={
          <Flex justify="between" align="center" flexGrow={1}>
            <Text>{t('Project Overrides')}</Text>
            <CompactSelect
              multiple
              clearable
              search
              menuTitle={t('Filter projects')}
              options={projects.map(project => ({
                value: project.id,
                label: project.slug,
                leadingItems: <ProjectBadge project={project} avatarSize={16} hideName />,
              }))}
              value={selectedProjectIds}
              onChange={options =>
                setSelectedProjectIds(options ? options.map(option => option.value) : [])
              }
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} size="xs">
                  {selectedProjectIds.length
                    ? t('%s selected', selectedProjectIds.length)
                    : t('All Projects')}
                </OverlayTrigger.Button>
              )}
            />
          </Flex>
        }
      >
        {selectedProjectIds.length > 0 && selectedOverridesQuery.isPending ? (
          <LoadingIndicator />
        ) : rows.length === 0 ? (
          <EmptyMessage>
            {t('No projects override the organization default channel.')}
          </EmptyMessage>
        ) : (
          rows.map(({projectId, channel}) => {
            const project = projects.find(item => item.id === projectId);
            if (!project) {
              return null;
            }
            return (
              <DefaultChannelField
                key={projectId}
                label={<ProjectBadge project={project} avatarSize={16} disableLink />}
                channel={channel}
                channelOptions={channelOptions}
                disabled={disabled}
                placeholder={
                  organizationChannelName
                    ? t('#%s (organization default)', organizationChannelName)
                    : undefined
                }
                onSave={channelId => saveProject(project, channelId)}
              />
            );
          })
        )}
      </FieldGroup>
      {selectedProjectIds.length === 0 && (
        <Pagination {...getPaginationProps(overridesQuery.data.headers.Link)} />
      )}
    </Fragment>
  );
}
