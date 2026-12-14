import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import * as Sentry from '@sentry/react';
import {skipToken, useQuery, useQueryClient} from '@tanstack/react-query';

import {useTimezone} from '@sentry/scraps/dateTime';

import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

import {assistedQueryApiOptions, startAssistedQuery} from './assistedQuery';
import type {
  AskSeerFinalResponse,
  AskSeerPollingResponse,
  AskSeerReferrer,
  AskSeerStartResponse,
  AskSeerStrategy,
  QueryTokensProps,
} from './types';
import {isSeerRawResponse} from './utils';

const POLL_INTERVAL = 500; // Poll every 500ms, matching Seer Explorer

const TRANSFORMATION_DATASET_FLAGS = {
  spans: 'visibility-explore-view',
  logs: 'ourlogs-enabled',
  tracemetrics: 'tracemetrics-enabled',
};

type SearchRun = {id: string | number; viaProxy: boolean};

/**
 * Determine if we should be polling for updates.
 */
const isPolling = (
  sessionData: AskSeerPollingResponse<QueryTokensProps>['session'],
  waitingForResponse: boolean
): boolean => {
  if (!sessionData && !waitingForResponse) {
    return false;
  }

  if (!sessionData) {
    return waitingForResponse;
  }

  // Poll while status is processing or there's a current step in progress
  return sessionData.status === 'processing' || !!sessionData.current_step;
};

interface UseAskSeerPollingOptions<T extends QueryTokensProps> {
  projectIds: number[];
  /**
   * Which surface started the run, used to pick the Seer referrer.
   */
  referrer: AskSeerReferrer;
  strategy: AskSeerStrategy;
  onError?: (error: Error) => void;
  options?: Record<string, unknown>;
  transformResponse?: (response: AskSeerFinalResponse<T>) => T[];
}

/** Start a search and poll its state until it completes or fails. */
export function useAskSeerPolling<T extends QueryTokensProps>(
  options: UseAskSeerPollingOptions<T>
) {
  const api = useApi();
  const queryClient = useQueryClient();
  const organization = useOrganization();
  const {slug: orgSlug, features} = organization;
  const timezone = useTimezone();
  // Use devtoolbar to toggle frontend FF value and pass this as an override (toggle for internal testing)
  const codeModeToggle = features.includes('seer-assisted-query-codemode');

  const [run, setRun] = useState<SearchRun | null>(null);
  const [waitingForResponse, setWaitingForResponse] = useState(false);
  const [startError, setStartError] = useState<Error | null>(null);
  const inFlightQueryRef = useRef<string | null>(null);

  const searchAgentApiOptions = useCallback(
    (id?: number | string) =>
      apiOptions.as<AskSeerPollingResponse<T>>()(
        '/organizations/$organizationIdOrSlug/search-agent/state/$runId/',
        {
          path:
            orgSlug && id
              ? {organizationIdOrSlug: orgSlug, runId: String(id)}
              : skipToken,
          staleTime: 0,
        }
      ),
    [orgSlug]
  );
  const runId = run?.id ?? null;
  const searchAgentQuery = useQuery({
    ...searchAgentApiOptions(run?.viaProxy ? undefined : run?.id),
    select: ({json}) => json.session,
    retry: false,
    refetchInterval: query => {
      if (query.state.status === 'error') {
        return false;
      }
      const sessionData = query.state.data?.json?.session ?? null;
      return isPolling(sessionData, waitingForResponse) ? POLL_INTERVAL : false;
    },
  });
  const assistedQuery = useQuery(
    assistedQueryApiOptions(orgSlug, run?.viaProxy ? String(run.id) : undefined)
  );
  const {
    data: sessionData = null,
    isPending,
    error: pollError,
  } = run?.viaProxy ? assistedQuery : searchAgentQuery;

  // Start a new search
  const submitQuery = useCallback(
    async (query: string) => {
      if (inFlightQueryRef.current === query) {
        return;
      }
      inFlightQueryRef.current = query;
      setWaitingForResponse(true);
      setStartError(null);

      try {
        // The legacy endpoint resolves the all-access-projects sentinel and model overrides.
        const viaProxy =
          features.includes('enable-harness-v2') &&
          features.includes('use-harness-v2-for-assisted-query') &&
          (options.strategy !== 'Issues' || features.includes('gen-ai-issues-search')) &&
          options.projectIds.length > 0 &&
          options.projectIds.every(id => Number.isInteger(id) && id > 0) &&
          options.options?.model_name === undefined;
        let newRunId: number | string | null | undefined;
        if (viaProxy) {
          const datasets = features.includes('explore-interpolation-and-smoothing')
            ? Object.entries(TRANSFORMATION_DATASET_FLAGS)
                .filter(([, flag]) => features.includes(flag))
                .map(([dataset]) => dataset)
            : [];
          newRunId = await startAssistedQuery(orgSlug, query, {
            strategy: options.strategy,
            projectIds: options.projectIds,
            timezone,
            crossEvent: features.includes('seer-assisted-query-cross-event-explorer'),
            transformationCapabilities: {datasets},
            metricContext: options.options?.metric_context,
          });
        } else {
          const response = (await api.requestPromise(
            getApiUrl('/organizations/$organizationIdOrSlug/search-agent/start/', {
              path: {organizationIdOrSlug: orgSlug},
            }),
            {
              method: 'POST',
              data: {
                natural_language_query: query,
                project_ids: options.projectIds,
                strategy: options.strategy,
                referrer: options.referrer,
                options: {...options.options, code_mode: codeModeToggle},
              },
            }
          )) as AskSeerStartResponse;
          newRunId = response.sentry_run_id ?? response.run_id;
        }

        if (!newRunId) {
          Sentry.captureMessage('Search agent start response missing run ID', 'error');
          // oxlint-disable-next-line react/todo
          throw new Error('Search agent start response missing run ID');
        }
        setRun({id: newRunId, viaProxy});

        if (!viaProxy) {
          queryClient.invalidateQueries({
            queryKey: searchAgentApiOptions(newRunId).queryKey,
          });
        }
      } catch (error) {
        const startErr = error instanceof Error ? error : new Error(String(error));
        inFlightQueryRef.current = null;
        setWaitingForResponse(false);
        setStartError(startErr);
        options.onError?.(startErr);
      }
    },
    [
      api,
      orgSlug,
      options,
      queryClient,
      codeModeToggle,
      features,
      timezone,
      searchAgentApiOptions,
    ]
  );

  useEffect(() => {
    if (!waitingForResponse) {
      inFlightQueryRef.current = null;
    }
  }, [waitingForResponse]);

  // Handle completion callback
  useEffect(() => {
    if (!waitingForResponse) {
      return;
    }
    const isStillProcessing =
      sessionData?.status === 'processing' || !!sessionData?.current_step;
    if (pollError || (sessionData && !isStillProcessing)) {
      // oxlint-disable-next-line react/set-state-in-effect
      setWaitingForResponse(false);
    }
  }, [waitingForResponse, sessionData, pollError]);

  // Reset function
  const reset = useCallback(() => {
    inFlightQueryRef.current = null;
    setRun(null);
    setWaitingForResponse(false);
    setStartError(null);
    if (run && !run.viaProxy) {
      queryClient.setQueryData(searchAgentApiOptions(run.id).queryKey, previous => ({
        ...previous,
        headers: previous?.headers ?? {},
        json: {session: null},
      }));
    }
  }, [queryClient, run, searchAgentApiOptions]);

  // Only show pending state after user has submitted a query
  const isActuallyPending = waitingForResponse || (!!runId && isPending);
  const finalResponse = sessionData?.final_response ?? null;
  const {transformResponse} = options;
  const queries = useMemo(() => {
    if (!finalResponse) {
      return [];
    }
    if (transformResponse) {
      return transformResponse(finalResponse);
    }
    return isSeerRawResponse(finalResponse) ? [] : [finalResponse];
  }, [finalResponse, transformResponse]);

  return {
    /**
     * Current session state, or null if no run exists.
     */
    sessionData,
    /**
     * Whether polling is active.
     */
    isPolling: isPolling(sessionData, waitingForResponse),
    /**
     * Whether we're waiting for a response (initial load or polling).
     */
    isSessionPending: isActuallyPending,
    /**
     * Whether the agent run errored, or polling for its state failed.
     */
    isSessionError: sessionData?.status === 'error' || !!pollError,
    /**
     * Whether the start request failed (use fallback).
     */
    startFailed: startError !== null,
    /**
     * Request error from starting the run or polling its state, if any.
     */
    requestError: startError ?? pollError,
    /**
     * Whether the run finished successfully, even if it produced no queries.
     */
    isCompleted: sessionData?.status === 'completed',
    /**
     * The final response (available when status is completed).
     */
    finalResponse,
    queries,
    /**
     * The final query string (available when status is completed).
     */
    finalQuery: sessionData?.final_query ?? null,
    /**
     * Unsupported reason if the query couldn't be translated.
     */
    unsupportedReason: sessionData?.unsupported_reason,
    /**
     * Current step being processed (if any).
     */
    currentStep: sessionData?.current_step ?? null,
    /**
     * Completed steps.
     */
    completedSteps: sessionData?.completed_steps ?? [],
    /**
     * Submit a natural language query to start the search agent.
     */
    submitQuery,
    /**
     * Reset the state to start fresh.
     */
    reset,
    /**
     * Current run ID.
     */
    runId,
  };
}
