import {useMutation} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {useFetchIntegrations} from 'sentry/components/group/externalIssuesList/useFetchIntegrations';
import {t} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {GroupIntegration} from 'sentry/types/integrations';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {
  getIntegrationDisplayName,
  getIntegrationIcon,
} from 'sentry/utils/integrationUtil';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {ExternalIssueAction, GroupIntegrationIssueResult} from './types';

const importExternalIssueForm = () =>
  import('sentry/components/externalIssues/externalIssueForm');

const UNNUDGED_ICON_PROVIDER_KEYS = new Set(['github', 'github_enterprise']);

interface IntegrationExternalIssueOptions {
  group: Group;
}

export function useIntegrationExternalIssues({
  group,
}: IntegrationExternalIssueOptions): GroupIntegrationIssueResult {
  const organization = useOrganization();
  const {
    data: integrations = [],
    isPending,
    refetch: refetchIntegrations,
  } = useFetchIntegrations({group, organization});

  const {mutate: unlinkIssue} = useMutation({
    mutationFn: ({
      integrationId,
      externalIssue,
    }: {
      externalIssue: string;
      integrationId: string;
    }) =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/issues/$issueId/integrations/$integrationId/',
          {
            path: {
              organizationIdOrSlug: organization.slug,
              issueId: group.id,
              integrationId,
            },
          }
        ),
        method: 'DELETE',
        options: {query: {externalIssue}},
      }),
    onSuccess: () => {
      toast.success(t('Successfully unlinked issue.'));
      refetchIntegrations();
    },
    onError: () => {
      toast.error(t('Unable to unlink issue.'));
    },
  });

  const activeIntegrations = integrations.filter(
    integration => integration.status === 'active'
  );

  const activeIntegrationsByProvider = activeIntegrations.reduce((acc, curr) => {
    const items = acc.get(curr.provider.key);

    if (items) {
      acc.set(curr.provider.key, [...items, curr]);
    } else {
      acc.set(curr.provider.key, [curr]);
    }
    return acc;
  }, new Map<string, GroupIntegration[]>());

  const results: GroupIntegrationIssueResult = {
    integrations: [],
    linkedIssues: [],
    isLoading: isPending,
  };

  for (const [providerKey, configurations] of activeIntegrationsByProvider.entries()) {
    const displayIcon = getIntegrationIcon(providerKey, 'sm');
    // Integrations can have multiple configurations, create an action for each configuration
    const actions = configurations
      .filter(config => config.externalIssues.length === 0)
      .map<ExternalIssueAction>(config => ({
        id: config.id,
        name: config.name,
        nameSubText: config.domainName ?? undefined,
        disabled: config.status === 'disabled',
        onClick: async () => {
          try {
            const {openExternalIssueModal} = await importExternalIssueForm();
            openExternalIssueModal({
              group,
              integration: config,
              onChange: refetchIntegrations,
              organization,
            });
          } catch {
            toast.error(t('Unable to open the issue form. Please try again.'));
          }
        },
      }));

    if (actions.length > 0) {
      // Roll up all configurations into a single integration item
      results.integrations.push({
        displayName: getIntegrationDisplayName(providerKey),
        key: `integration-${providerKey}`,
        displayIcon,
        actions,
      });
    }

    // If any configuration has an external issue linked, display it
    results.linkedIssues.push(
      ...configurations
        .filter(config => config.externalIssues.length > 0)
        .map<GroupIntegrationIssueResult['linkedIssues'][number]>(config => ({
          key: `integration-linked-${config.externalIssues[0]!.id}`,
          displayName: config.externalIssues[0]!.key,
          displayIcon,
          displayIconOffset: UNNUDGED_ICON_PROVIDER_KEYS.has(providerKey) ? 0 : undefined,
          url: config.externalIssues[0]!.url,
          title: config.externalIssues[0]!.title,
          onUnlink: () => {
            // Currently we do not support a case where there is multiple external issues.
            // For example, we shouldn't have more than 1 jira ticket created for an issue for each jira configuration.
            const issue = config.externalIssues[0];

            unlinkIssue({integrationId: config.id, externalIssue: issue!.id});
          },
        }))
    );
  }

  return results;
}
