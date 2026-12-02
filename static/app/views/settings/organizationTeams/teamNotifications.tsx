import {Fragment} from 'react';
import {IconDelete} from '@sentry/icons/delete';
import {useMutation, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {DisplayField} from '@sentry/scraps/form';
import {Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {EmptyMessage} from 'sentry/components/emptyMessage';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import type {ExternalTeam, Integration} from 'sentry/types/integrations';
import type {Team} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {toTitleCase} from 'sentry/utils/string/toTitleCase';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {BreadcrumbTitle} from 'sentry/views/settings/components/settingsBreadcrumb/breadcrumbTitle';
import {ProjectPermissionAlert} from 'sentry/views/settings/project/projectPermissionAlert';

const DOCS_LINK =
  'https://docs.sentry.io/product/integrations/notification-incidents/slack/#team-notifications';
const NOTIFICATION_PROVIDERS = ['slack'];

function TeamNotificationSettingsPanel({
  team,
  integrations,
  onDelete,
}: {
  integrations: Integration[];
  onDelete: (externalTeam: ExternalTeam) => void;
  team: Team;
}) {
  const organization = useOrganization();

  const notificationIntegrations = integrations.filter(integration =>
    NOTIFICATION_PROVIDERS.includes(integration.provider.key)
  );
  if (!notificationIntegrations.length) {
    return (
      <EmptyMessage>
        {t('No Notification Integrations have been installed yet.')}
      </EmptyMessage>
    );
  }

  const integrationsById = Object.fromEntries(
    notificationIntegrations.map(integration => [integration.id, integration])
  );

  const linkedTeams = (team.externalTeams ?? []).flatMap(externalTeam => {
    const integration = integrationsById[externalTeam.integrationId];
    return integration && NOTIFICATION_PROVIDERS.includes(externalTeam.provider)
      ? [{externalTeam, integration}]
      : [];
  });

  if (!linkedTeams.length) {
    return (
      <EmptyMessage>
        <Stack gap="md">
          <Text>{t('No teams have been linked yet.')}</Text>
          <Text size="sm" variant="muted">
            {tct('Head over to Slack and type [code] to get started. [link].', {
              code: <code>/sentry link team</code>,
              link: <ExternalLink href={DOCS_LINK}>{t('Learn more')}</ExternalLink>,
            })}
          </Text>
        </Stack>
      </EmptyMessage>
    );
  }

  const hasWriteAccess = hasEveryAccess(['team:write'], {organization, team});

  return (
    <Stack>
      {linkedTeams.map(({externalTeam, integration}, index) => (
        <Fragment key={externalTeam.id}>
          {index > 0 && <Stack.Separator borderColor="secondary" />}
          <DisplayField.Row
            padding="xl"
            label={`${toTitleCase(externalTeam.provider)}:${integration.name}`}
            hintText={tct('Unlink this channel in Slack with [code]. [link].', {
              code: <code>/sentry unlink team</code>,
              link: <ExternalLink href={DOCS_LINK}>{t('Learn more')}</ExternalLink>,
            })}
          >
            <Flex align="center" justify="between" gap="xl">
              <Text>{externalTeam.externalName}</Text>
              <Tooltip
                title={t(
                  'You must be an organization owner, manager or admin to remove a Slack team link'
                )}
                disabled={hasWriteAccess}
              >
                <Confirm
                  disabled={!hasWriteAccess}
                  onConfirm={() => onDelete(externalTeam)}
                  message={t('Are you sure you want to remove this Slack team link?')}
                >
                  <Button icon={<IconDelete />} disabled={!hasWriteAccess}>
                    {t('Unlink')}
                  </Button>
                </Confirm>
              </Tooltip>
            </Flex>
          </DisplayField.Row>
        </Fragment>
      ))}
    </Stack>
  );
}

export default function TeamNotificationSettings() {
  const params = useParams<{teamId: string}>();
  const organization = useOrganization();

  const {
    data: team,
    isPending: isTeamPending,
    isError: isTeamError,
    refetch: refetchTeam,
  } = useQuery(
    apiOptions.as<Team>()('/teams/$organizationIdOrSlug/$teamIdOrSlug/', {
      path: {organizationIdOrSlug: organization.slug, teamIdOrSlug: params.teamId},
      query: {expand: ['externalTeams']},
      staleTime: 0,
    })
  );

  const {
    data: integrations,
    isPending: isIntegrationsPending,
    isError: isIntegrationsError,
    refetch: refetchIntegrations,
  } = useQuery(
    apiOptions.as<Integration[]>()('/organizations/$organizationIdOrSlug/integrations/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {includeConfig: '0'},
      staleTime: 0,
    })
  );

  const {mutateAsync: deleteExternalTeam} = useMutation({
    mutationFn: ({
      teamIdOrSlug,
      externalTeamId,
    }: {
      externalTeamId: string;
      teamIdOrSlug: string;
    }) =>
      fetchMutation({
        url: getApiUrl(
          '/teams/$organizationIdOrSlug/$teamIdOrSlug/external-teams/$externalTeamId/',
          {path: {organizationIdOrSlug: organization.slug, teamIdOrSlug, externalTeamId}}
        ),
        method: 'DELETE',
      }),
  });

  if (isTeamPending || isIntegrationsPending) {
    return (
      <Fragment>
        <BreadcrumbTitle title={t('Notifications')} />
        <LoadingIndicator />
      </Fragment>
    );
  }

  if (isTeamError || isIntegrationsError) {
    return (
      <Fragment>
        <BreadcrumbTitle title={t('Notifications')} />
        <LoadingError
          onRetry={() => {
            refetchTeam();
            refetchIntegrations();
          }}
        />
      </Fragment>
    );
  }

  const handleDelete = async (externalTeam: ExternalTeam) => {
    try {
      await deleteExternalTeam({
        teamIdOrSlug: team.slug,
        externalTeamId: externalTeam.id,
      });
      toast.success(t('Deletion successful'));
    } catch {
      toast.error(t('An error occurred'));
    }

    refetchTeam();
    refetchIntegrations();
  };

  return (
    <Fragment>
      <BreadcrumbTitle title={t('Notifications')} />
      <SentryDocumentTitle
        title={t('%s Team Notification Settings', `#${params.teamId}`)}
      />
      <ProjectPermissionAlert access={['team:write']} team={team} />
      <Panel>
        <PanelHeader>{t('Notifications')}</PanelHeader>
        <PanelBody>
          <TeamNotificationSettingsPanel
            team={team}
            integrations={integrations}
            onDelete={handleDelete}
          />
        </PanelBody>
      </Panel>
    </Fragment>
  );
}
