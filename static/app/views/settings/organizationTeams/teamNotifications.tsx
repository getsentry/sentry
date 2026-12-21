import {Fragment} from 'react';
import {IconDelete} from '@sentry/icons/delete';
import {useMutation, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {EmptyState} from '@sentry/scraps/emptyState';
import {DisplayField, FieldGroup} from '@sentry/scraps/form';
import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';
import {Tooltip} from '@sentry/scraps/tooltip';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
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

  const notificationIntegrations = integrations.filter(integration =>
    NOTIFICATION_PROVIDERS.includes(integration.provider.key)
  );
  const integrationsById = Object.fromEntries(
    notificationIntegrations.map(integration => [integration.id, integration])
  );
  const linkedTeams = (team.externalTeams ?? []).flatMap(externalTeam => {
    const integration = integrationsById[externalTeam.integrationId];
    return integration ? [{externalTeam, integration}] : [];
  });
  const hasWriteAccess = hasEveryAccess(['team:write'], {organization, team});

  return (
    <Fragment>
      <BreadcrumbTitle title={t('Notifications')} />
      <SentryDocumentTitle
        title={t('%s Team Notification Settings', `#${params.teamId}`)}
      />
      <ProjectPermissionAlert access={['team:write']} team={team} />
      <FieldGroup title={t('Notifications')}>
        {!notificationIntegrations.length && (
          <EmptyState
            padding="xl"
            title={t('No Notification Integrations have been installed yet.')}
          />
        )}
        {notificationIntegrations.length > 0 && !linkedTeams.length && (
          <EmptyState
            padding="xl"
            title={t('No teams have been linked yet.')}
            description={tct(
              'Head over to Slack and type [code] to get started. [link].',
              {
                code: <code>/sentry link team</code>,
                link: <ExternalLink href={DOCS_LINK}>{t('Learn more')}</ExternalLink>,
              }
            )}
          />
        )}
        {linkedTeams.map(({externalTeam, integration}) => (
          <DisplayField.Row
            key={externalTeam.id}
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
                  onConfirm={() => handleDelete(externalTeam)}
                  message={t('Are you sure you want to remove this Slack team link?')}
                >
                  <Button icon={<IconDelete />} disabled={!hasWriteAccess}>
                    {t('Unlink')}
                  </Button>
                </Confirm>
              </Tooltip>
            </Flex>
          </DisplayField.Row>
        ))}
      </FieldGroup>
    </Fragment>
  );
}
