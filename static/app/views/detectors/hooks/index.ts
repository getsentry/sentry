import type {QueryClient} from '@tanstack/react-query';
import {queryOptions, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {getWorkflowEngineResponseErrorMessage} from 'sentry/components/workflowEngine/getWorkflowEngineResponseErrorMessage';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {
  type BaseDetectorUpdatePayload,
  type Detector,
  type IssueStreamDetector,
  type MetricDetector,
  type UptimeDetector,
} from 'sentry/types/workflowEngine/detectors';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

interface DetectorTypeMap {
  issue_stream: IssueStreamDetector;
  metric_issue: MetricDetector;
  uptime: UptimeDetector;
}

type DetectorByType<T extends keyof DetectorTypeMap | undefined> =
  T extends keyof DetectorTypeMap ? DetectorTypeMap[T] : Detector;

interface UseDetectorsApiOptionsParams<
  TType extends keyof DetectorTypeMap | undefined = undefined,
> {
  cursor?: string;
  ids?: string[];
  /**
   * By default, issue stream detectors are excluded from the query,
   * because they are opaque to the user in the UI and only used to
   * make connections to alerts.
   */
  includeIssueStreamDetectors?: boolean;
  limit?: number;
  projects?: number[];
  query?: string;
  sortBy?: string;
  /**
   * When set, the query automatically includes `type:{value}` and
   * the return type narrows to the matching detector subtype.
   */
  type?: TType;
}

const createDetectorQuery = (
  query: string | undefined,
  options: {includeIssueStreamDetectors: boolean; type?: string}
) => {
  const parts: string[] = [];
  if (!options.includeIssueStreamDetectors) {
    parts.push('!type:issue_stream');
  }
  if (options.type) {
    parts.push(`type:${options.type}`);
  }
  if (query) {
    parts.push(query);
  }
  return parts.join(' ') || undefined;
};

export function detectorListApiOptions<
  TType extends keyof DetectorTypeMap | undefined = undefined,
>(
  organization: Organization,
  {
    query,
    sortBy,
    projects,
    limit,
    cursor,
    ids,
    type,
    includeIssueStreamDetectors = false,
  }: UseDetectorsApiOptionsParams<TType> = {}
) {
  return queryOptions({
    ...apiOptions.as<Array<DetectorByType<TType>>>()(
      '/organizations/$organizationIdOrSlug/detectors/',
      {
        path: {organizationIdOrSlug: organization.slug},
        query: {
          query: createDetectorQuery(query, {includeIssueStreamDetectors, type}),
          sortBy,
          project: projects,
          per_page: limit,
          cursor,
          id: ids,
        },
        staleTime: 0,
      }
    ),
    retry: false,
  });
}

type MetricDetectorQuota = {count: number; hasReachedLimit: boolean; limit: number};

export function metricDetectorQuotaApiOptions(organization: Organization) {
  return apiOptions.as<MetricDetectorQuota>()(
    '/organizations/$organizationIdOrSlug/detectors/metric-detector-quota/',
    {path: {organizationIdOrSlug: organization.slug}, staleTime: 5 * 1000}
  );
}

/**
 * Returns a query key prefix that matches all detector list queries
 * regardless of filters. Use with `invalidateQueries` after mutations.
 */
export function allDetectorListsQueryKey(organization: Organization) {
  return detectorListApiOptions(organization, {includeIssueStreamDetectors: true})
    .queryKey;
}

/** Call after any detector mutation so lists and the metric detector quota refetch. */
export function invalidateDetectorQueries(
  queryClient: QueryClient,
  organization: Organization
) {
  queryClient.invalidateQueries({queryKey: allDetectorListsQueryKey(organization)});
  queryClient.invalidateQueries({
    queryKey: metricDetectorQuotaApiOptions(organization).queryKey,
  });
}

export function useCreateDetector({
  showErrorToast = true,
}: {showErrorToast?: boolean} = {}) {
  const org = useOrganization();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (data: BaseDetectorUpdatePayload) =>
      fetchMutation<Detector>({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/projects/$projectIdOrSlug/detectors/',
          {path: {organizationIdOrSlug: org.slug, projectIdOrSlug: data.projectId}}
        ),
        method: 'POST',
        data: {...data},
      }),
    onSuccess: () => {
      invalidateDetectorQueries(queryClient, org);
    },
    onError: () => {
      if (showErrorToast) {
        toast.error(t('Unable to create monitor'));
      }
    },
  });
}

export function useUpdateDetector<T extends Detector = Detector>({
  showErrorToast = true,
}: {showErrorToast?: boolean} = {}) {
  const org = useOrganization();
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (
      data: {detectorId: string} & Partial<BaseDetectorUpdatePayload>
    ): Promise<T> =>
      api.requestPromise(
        getApiUrl('/organizations/$organizationIdOrSlug/detectors/$detectorId/', {
          path: {organizationIdOrSlug: org.slug, detectorId: data.detectorId},
        }),
        {method: 'PUT', data}
      ),
    onSuccess: (_, data) => {
      invalidateDetectorQueries(queryClient, org);
      queryClient.invalidateQueries({
        queryKey: detectorDetailsApiOptions({
          orgSlug: org.slug,
          detectorId: data.detectorId,
        }).queryKey,
      });
    },
    onError: error => {
      if (showErrorToast) {
        toast.error(
          (error instanceof RequestError
            ? getWorkflowEngineResponseErrorMessage(error.responseJSON)
            : undefined) ?? t('Unable to update monitor')
        );
      }
    },
  });
}

export const detectorDetailsApiOptions = <T extends Partial<Detector> = Detector>({
  orgSlug,
  detectorId,
}: {
  detectorId: string;
  orgSlug: string;
}) =>
  apiOptions.as<T>()('/organizations/$organizationIdOrSlug/detectors/$detectorId/', {
    path: {organizationIdOrSlug: orgSlug, detectorId},
    staleTime: 0,
  });

export const makeDetectorDetailsQueryKey = (params: {
  detectorId: string;
  orgSlug: string;
}) => detectorDetailsApiOptions(params).queryKey;

export function useDetectorQuery<T extends Detector = Detector>(
  detectorId: string,
  options: Pick<
    ReturnType<typeof detectorDetailsApiOptions<T>>,
    'enabled' | 'retry' | 'staleTime' | 'refetchOnWindowFocus' | 'refetchInterval'
  > = {}
) {
  const org = useOrganization();

  return useQuery({
    ...detectorDetailsApiOptions<T>({orgSlug: org.slug, detectorId}),
    staleTime: 0,
    retry: false,
    ...options,
  });
}
