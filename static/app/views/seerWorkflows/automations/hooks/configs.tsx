import {
  keepPreviousData,
  skipToken,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';

import {apiOptions, selectJson, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {
  SeerWorkflowConfigCreateRequest,
  SeerWorkflowConfigResponse,
  SeerWorkflowConfigsResponse,
  SeerWorkflowConfigUpdateRequest,
} from 'sentry/views/seerWorkflows/types';
import {
  useAutomationsEnabled,
  type AutomationQueryOptions,
} from 'sentry/views/seerWorkflows/utils';

function useConfigUrls(configId = '') {
  const organization = useOrganization();
  return {
    configsUrl: getApiUrl(
      '/organizations/$organizationIdOrSlug/seer/workflows/configs/',
      {path: {organizationIdOrSlug: organization.slug}}
    ),
    configsFilter: apiOptions.queryFilter(
      '/organizations/$organizationIdOrSlug/seer/workflows/configs/',
      {path: {organizationIdOrSlug: organization.slug}}
    ),
    configUrl: getApiUrl(
      '/organizations/$organizationIdOrSlug/seer/workflows/configs/$configId/',
      {path: {organizationIdOrSlug: organization.slug, configId}}
    ),
  };
}

export type ConfigListFilters = {
  createdBy: string[];
  cursor: string | undefined;
  /**
   * Undefined lists automations for every project
   */
  project: number[] | undefined;
  query: string;
  strategy: string[];
};

/**
 * Fetches one page of the organization's automation configs matching `filters`, with
 * the response headers that hold the page links. `options` override the query's options.
 */
export function useFetchConfigPage(
  filters: ConfigListFilters,
  options: AutomationQueryOptions = {}
) {
  const organization = useOrganization();
  const automationsEnabled = useAutomationsEnabled();

  return useQuery({
    ...apiOptions.as<SeerWorkflowConfigsResponse>()(
      '/organizations/$organizationIdOrSlug/seer/workflows/configs/',
      {
        path: automationsEnabled ? {organizationIdOrSlug: organization.slug} : skipToken,
        query: {...filters, query: filters.query || undefined},
        staleTime: 0,
      }
    ),
    select: selectJsonWithHeaders,
    placeholderData: keepPreviousData,
    ...options,
  });
}

/**
 * Fetches the organization's automation configs. Pass `ids` to only fetch those configs;
 * an empty list fetches nothing. `options` override the query's options.
 */
export function useFetchConfigs(
  {ids}: {ids?: string[]} = {},
  options: AutomationQueryOptions = {}
) {
  const organization = useOrganization();
  const automationsEnabled = useAutomationsEnabled();

  return useQuery({
    ...apiOptions.as<SeerWorkflowConfigsResponse>()(
      '/organizations/$organizationIdOrSlug/seer/workflows/configs/',
      {
        path:
          automationsEnabled && ids?.length !== 0
            ? {organizationIdOrSlug: organization.slug}
            : skipToken,
        query: {id: ids},
        staleTime: 0,
      }
    ),
    select: data => selectJson(data).configs,
    ...options,
  });
}

/**
 * Creates an automation's config and refetches the organization's configs.
 */
export function useCreateConfig() {
  const queryClient = useQueryClient();
  const {configsUrl, configsFilter} = useConfigUrls();

  return useMutation({
    mutationFn: (data: SeerWorkflowConfigCreateRequest) =>
      fetchMutation<SeerWorkflowConfigResponse>({url: configsUrl, method: 'POST', data}),
    onSuccess: () => queryClient.invalidateQueries(configsFilter),
  });
}

function getUpdateConfigMutationKey(configId: string) {
  return ['seer-workflow-config-update', configId];
}

/**
 * Whether any update to the automation's config is in flight.
 */
export function useIsUpdatingConfig({configId}: {configId: string}) {
  return useIsMutating({mutationKey: getUpdateConfigMutationKey(configId)}) > 0;
}

/**
 * Updates an automation's config and refetches the organization's configs.
 */
export function useUpdateConfig({configId}: {configId: string}) {
  const queryClient = useQueryClient();
  const {configsFilter, configUrl} = useConfigUrls(configId);

  return useMutation({
    mutationKey: getUpdateConfigMutationKey(configId),
    mutationFn: (data: SeerWorkflowConfigUpdateRequest) =>
      fetchMutation<SeerWorkflowConfigResponse>({url: configUrl, method: 'PUT', data}),
    onSuccess: () => queryClient.invalidateQueries(configsFilter),
  });
}

/**
 * Triggers a manual run of an automation and refetches the organization's runs.
 */
export function useManualRun({configId}: {configId: string}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const manualRunUrl = getApiUrl(
    '/organizations/$organizationIdOrSlug/seer/workflows/manual-run/',
    {path: {organizationIdOrSlug: organization.slug}}
  );

  return useMutation({
    mutationFn: () =>
      fetchMutation({url: manualRunUrl, method: 'POST', data: {configId}}),
    onSuccess: () =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter(
          '/organizations/$organizationIdOrSlug/seer/workflows/runs/',
          {path: {organizationIdOrSlug: organization.slug}}
        )
      ),
  });
}

/**
 * Deletes an automation's config and refetches the organization's configs.
 */
export function useDeleteConfig({configId}: {configId: string}) {
  const queryClient = useQueryClient();
  const {configsFilter, configUrl} = useConfigUrls(configId);

  return useMutation({
    mutationFn: () => fetchMutation({url: configUrl, method: 'DELETE'}),
    onSuccess: () => queryClient.invalidateQueries(configsFilter),
  });
}
