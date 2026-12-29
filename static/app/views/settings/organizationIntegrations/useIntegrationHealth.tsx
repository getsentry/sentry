import {useCallback, useEffect, useMemo, useState} from 'react';
import {useInfiniteQuery, useMutation, useQueryClient} from '@tanstack/react-query';
import omit from 'lodash/omit';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {Integration} from 'sentry/types/integrations';
import type {Organization} from 'sentry/types/organization';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getIntegrationStatus} from 'sentry/utils/integrationUtil';
import {fetchMutation} from 'sentry/utils/queryClient';

/**
 * Whether Sentry could last reach and log in to an integration.
 */
export interface IntegrationHealth {
  firstFailedAt: string | null;
  integrationId: string;
  lastFailedAt: string | null;
  lastSuccessAt: string | null;
  /**
   * Why Sentry can't access the integration, such as `ip_allow_list`. Null when it can.
   */
  reason: string | null;
  requirement: string;
}

/**
 * A check usually takes seconds, but Sentry retries a server that doesn't respond for a few
 * minutes before it gives up.
 */
const FAST_POLL_INTERVAL = 5_000;
const FAST_POLL_DURATION = 30_000;
const SLOW_POLL_INTERVAL = 30_000;
const CHECK_TIMEOUT = 10 * 60_000;

/** A check that someone asked for on this page. */
interface HealthCheck {
  integrationName: string;
  /** Only a result newer than this one answers the check. */
  previouslyCheckedAt: number;
  startedAt: number;
}

export type HealthCheckStatus = 'checking' | 'done';

function getCheckedAt(health: IntegrationHealth | undefined) {
  return Math.max(
    ...[health?.lastFailedAt, health?.lastSuccessAt].map(date =>
      date ? Date.parse(date) : 0
    )
  );
}

/**
 * The health of the organization's integrations, by integration id. Integrations that Sentry
 * hasn't checked yet are missing. A failed request also returns nothing: this only adds
 * information to pages that work without it.
 *
 * `checkAgain` checks one integration now. A repository sync is what checks an integration, so
 * this starts one and polls until a newer result shows up. Some syncs end without a result,
 * such as when the provider limits Sentry's requests, so it gives up after a while.
 * `cancelCheck` stops waiting, for an integration that's being uninstalled.
 *
 * Reconnecting an integration already starts a sync, so `awaitReconnectCheck` only waits for its
 * result. Call `refreshHealth` before reconnecting: an older result must not look like the answer.
 *
 * Only `integrations` can be checked. One that stops being active gets no result, so its check
 * ends without a word: its status already says what happened.
 */
export function useIntegrationHealth(
  organization: Organization,
  integrations: Integration[] = []
) {
  const [checks, setChecks] = useState<Record<string, HealthCheck>>({});

  const queryClient = useQueryClient();

  const enabled = organization.features.includes('integration-health');
  const isPending = (
    id: string,
    check: HealthCheck,
    results: Map<string, IntegrationHealth>
  ) =>
    getCheckedAt(results.get(id)) <= check.previouslyCheckedAt &&
    integrations.some(
      integration =>
        integration.id === id && getIntegrationStatus(integration) === 'active'
    );

  const healthOptions = apiOptions.asInfinite<IntegrationHealth[]>()(
    '/organizations/$organizationIdOrSlug/integrations/health/',
    {path: {organizationIdOrSlug: organization.slug}, staleTime: 0}
  );
  const result = useInfiniteQuery({
    ...healthOptions,
    enabled,
    retry: false,
    refetchInterval: query => {
      const results = getHealthById(query.state.data?.pages);
      const pending = Object.entries(checks).filter(([id, check]) =>
        isPending(id, check, results)
      );
      if (pending.length === 0) {
        return false;
      }
      const newestStart = Math.max(...pending.map(([, check]) => check.startedAt));
      return Date.now() - newestStart > FAST_POLL_DURATION
        ? SLOW_POLL_INTERVAL
        : FAST_POLL_INTERVAL;
    },
    // Fixing the problem usually means going to the provider's site in another tab.
    refetchIntervalInBackground: true,
  });
  useFetchAllPages({result, enabled});
  const {data, refetch} = result;

  const healthById = useMemo(() => getHealthById(data?.pages), [data]);

  const [nextToExpire] = Object.entries(checks)
    .filter(([id, check]) => isPending(id, check, healthById))
    .sort(([, a], [, b]) => a.startedAt - b.startedAt);
  const expiringId = nextToExpire?.[0];
  const expiringCheck = nextToExpire?.[1];

  // An integration that was uninstalled since the page loaded has no health anymore. Its status
  // says so, and without the latest one the integration would look like it works.
  const refreshIntegrations = useCallback(
    () =>
      queryClient.invalidateQueries(
        apiOptions.queryFilter('/organizations/$organizationIdOrSlug/integrations/', {
          path: {organizationIdOrSlug: organization.slug},
        })
      ),
    [queryClient, organization.slug]
  );

  useEffect(() => {
    const timeout =
      expiringId && expiringCheck
        ? window.setTimeout(
            () => {
              setChecks(current => omit(current, expiringId));
              refreshIntegrations();
              toast.error(
                t(
                  "We couldn't get a result for %s. Try again later.",
                  expiringCheck.integrationName
                )
              );
            },
            expiringCheck.startedAt + CHECK_TIMEOUT - Date.now()
          )
        : undefined;
    return () => window.clearTimeout(timeout);
  }, [expiringId, expiringCheck, refreshIntegrations]);

  const {mutate: checkAgain} = useMutation({
    mutationFn: async (integration: Integration) => {
      // The page may have been open for a while. Without the latest result to compare with, one
      // from before this check would look like its answer.
      const latest = await queryClient.fetchQuery(
        apiOptions.as<IntegrationHealth[]>()(
          '/organizations/$organizationIdOrSlug/integrations/health/',
          {
            path: {organizationIdOrSlug: organization.slug},
            query: {integrationId: integration.id},
            staleTime: 0,
          }
        )
      );
      const previouslyCheckedAt = getCheckedAt(
        getHealthById([latest]).get(integration.id)
      );
      setChecks(current => {
        const check = current[integration.id];
        return check
          ? {...current, [integration.id]: {...check, previouslyCheckedAt}}
          : current;
      });
      return fetchMutation({
        method: 'POST',
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/integrations/$integrationId/repo-sync/',
          {path: {organizationIdOrSlug: organization.slug, integrationId: integration.id}}
        ),
      });
    },
    onMutate: integration =>
      setChecks(others => ({
        ...others,
        [integration.id]: {
          integrationName: integration.name,
          // No result counts until the check has started.
          previouslyCheckedAt: Infinity,
          startedAt: Date.now(),
        },
      })),
    onSuccess: () => {
      refetch();
      refreshIntegrations();
    },
    onError: (_error, integration) => {
      setChecks(current => omit(current, integration.id));
      toast.error(t("Couldn't check %s. Try again.", integration.name));
    },
  });

  const refreshHealth = useCallback(() => {
    refetch();
  }, [refetch]);

  const awaitReconnectCheck = (integration: Integration) => {
    // The install flow calls this from the render it was opened in, so `healthById` may be old.
    const latest = getHealthById(queryClient.getQueryData(healthOptions.queryKey)?.pages);
    setChecks(others => ({
      ...others,
      [integration.id]: {
        integrationName: integration.name,
        previouslyCheckedAt: getCheckedAt(latest.get(integration.id)),
        startedAt: Date.now(),
      },
    }));
    refetch();
    refreshIntegrations();
  };

  const cancelCheck = useCallback(
    (integration: Integration) => setChecks(current => omit(current, integration.id)),
    []
  );

  const checkStatusById = useMemo(
    () =>
      new Map(
        Object.entries(checks).map(([id, check]): [string, HealthCheckStatus] => [
          id,
          getCheckedAt(healthById.get(id)) > check.previouslyCheckedAt
            ? 'done'
            : 'checking',
        ])
      ),
    [checks, healthById]
  );

  return {
    healthById,
    checkStatusById,
    checkAgain,
    refreshHealth,
    awaitReconnectCheck,
    cancelCheck,
  };
}

function getHealthById(pages: Array<{json: IntegrationHealth[]}> | undefined) {
  return new Map(
    pages
      ?.flatMap(page => page.json)
      .filter(health => health.requirement === 'access')
      .map(health => [health.integrationId, health])
  );
}

/**
 * Whether to tell people the integration isn't working. A disabled or uninstalled integration
 * already says so with its own status.
 */
export function isIntegrationBroken(
  integration: Integration,
  health: IntegrationHealth | undefined
) {
  return getIntegrationStatus(integration) === 'active' && !!health?.reason;
}
