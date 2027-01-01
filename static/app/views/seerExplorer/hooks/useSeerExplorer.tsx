import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {useTimezone} from '@sentry/scraps/dateTime';
import {toast} from '@sentry/scraps/toast';

import {getRefusedPRMessage} from 'sentry/components/seer/outOfCredits/messages';
import {t} from 'sentry/locale';
import type {SeerExplorerChatReferrer} from 'sentry/types/seerExplorer';
import {trackAnalytics} from 'sentry/utils/analytics';
import {parseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {uniqueId} from 'sentry/utils/guid';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  invalidateSeerModelQueries,
  useChatModelSelection,
  type SeerModelSelection,
} from 'sentry/views/seerExplorer/chatModels';
import {
  toChatPromptMetadata,
  type ChatPrompt,
} from 'sentry/views/seerExplorer/chatPrompt';
import type {LLMContextLocation} from 'sentry/views/seerExplorer/contexts/llmContextTypes';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {
  isOutOfCreditsPRState,
  type Block,
  type RepoPRState,
  type RespondToUserInputOptions,
  type SeerExplorerResponse,
  type SeerExplorerRunId,
} from 'sentry/views/seerExplorer/types';
import {
  isHarnessConversationId,
  makeSeerExplorerQueryKey,
  seerExplorerApiOptions,
  usePageReferrer,
} from 'sentry/views/seerExplorer/utils';

import {
  ANSWER_PROMPT_MUTATION_KEY,
  SEND_MESSAGE_MUTATION_KEY,
  useIsSeerChatBusy,
  useIsSendingToSeerChat,
  useMessageInFlight,
  useSeerChatKey,
  type SentMessage,
} from './useIsSeerChatBusy';
import {usePageContextCapture} from './usePageContextCapture';

type SeerExplorerChatResponse = {
  message: Block;
  run_id: number;
  sentry_run_id?: string | null;
};

/** Session data before and after a request's optimistic update, used to roll it back. */
type SessionSnapshot = {
  optimisticData: SeerExplorerResponse | undefined;
  previousData: SeerExplorerResponse | undefined;
};

type SeerExplorerUpdateResponse = {run_id: number};

/**
 * Build the explorer-update endpoint URL. `runId` can originate from an
 * attacker-controlled `explorerRunId` deep link, so it must be encoded to
 * prevent path traversal in the resulting same-origin POST.
 */
const makeExplorerUpdateUrl = (orgSlug: string, runId: SeerExplorerRunId | null) =>
  getApiUrl('/organizations/$organizationIdOrSlug/seer/explorer-update/$runId/', {
    path: {organizationIdOrSlug: orgSlug, runId: String(runId)},
  });

const getOptimisticAssistantTexts = () => [
  t('Looking around...'),
  t('One sec...'),
  t('Following breadcrumbs...'),
  t('Onboarding...'),
  t('Hold tight...'),
  t('Gathering threads...'),
  t('Tracing the answer...'),
  t('Stacking ideas...'),
  t('Profiling your project...'),
  t('Span by span...'),
  t('Rolling logs...'),
  t('Replaying prod...'),
  t('Scanning the error-waves...'),
];

// The Seer backend sends 'Thinking...' as message.content on in-flight blocks
// (see add_loading_response_block in the Seer service). Normalize it to null at
// the API boundary so downstream code never encounters the sentinel.
const THINKING_SENTINEL = 'Thinking...';

// Keyed on the server's block object, which query structural sharing keeps stable across polls, so
// an unchanged block normalizes to the same object every time and memoized rows can skip it.
const normalizedBlockCache = new WeakMap<Block, Block>();

function normalizeBlocks(blocks: Block[] | undefined): Block[] {
  if (!blocks) {
    return [];
  }
  return blocks.map(block => {
    if (block.message.content !== THINKING_SENTINEL) {
      return block;
    }
    let normalized = normalizedBlockCache.get(block);
    if (!normalized) {
      normalized = {...block, message: {...block.message, content: null}};
      normalizedBlockCache.set(block, normalized);
    }
    return normalized;
  });
}

const firstSendsToStop = new Set<string>();

/**
 * Whether Seer turned an answer away because it isn't waiting on that input any more, which
 * happens when another answer to it got there first.
 */
function isInputNotPendingError(error: RequestError) {
  return error.status === 409 && error.responseJSON?.code === 'input_not_pending';
}

export const useSeerExplorer = () => {
  const queryClient = useQueryClient();
  const organization = useOrganization({allowNull: true});
  const orgSlug = organization?.slug;
  const capturePageContext = usePageContextCapture();
  const {getPageReferrer} = usePageReferrer();
  const timezone = useTimezone();

  const {
    runId,
    newChatId,
    chatStates,
    chatPrompt: pendingChatPrompt,
  } = useSeerExplorerChatState();
  const chatKey = useSeerChatKey();
  const dispatch = useSeerExplorerChatDispatch();
  const [lastSentMessage, setLastSentMessage] = useState<SentMessage | null>(null);
  const [hasSentInterrupt, setHasSentInterrupt] = useState(false);
  // The chat this panel created last and the model its first message sent, which we know
  // before its state loads.
  const [createdChat, setCreatedChat] = useState<{
    runId: SeerExplorerRunId;
    selection: SeerModelSelection | undefined;
  } | null>(null);
  // Set when the last chat message or user-input response failed, so the UI can show an
  // alert until a later request succeeds. `query` is the failed chat message, if any,
  // so the draft can be restored, and `chatPrompt` the question it answered.
  // `isOutOfCredits` marks a message refused for Seer credits, which gets the credits
  // notice instead of that alert.
  const [requestError, setRequestError] = useState<{
    chatKey: SeerExplorerRunId;
    chatPrompt?: ChatPrompt;
    creditDenialReason?: SeerCreditDenialReason;
    isOutOfCredits?: boolean;
    query?: string;
    referrer?: SeerExplorerChatReferrer;
  } | null>(null);
  const previousPRStatesRef = useRef<Record<string, RepoPRState>>({});
  // The most recent in-flight chat message or user-input response per conversation. Only its
  // outcome may roll back that conversation's session data, so an older request settling late
  // can't restore a stale snapshot over a newer one. Entries are removed once that request
  // settles, so the map only ever holds conversations with a request in flight.
  const latestRequestIdByChatRef = useRef(new Map<SeerExplorerRunId, string>());
  // The conversation on screen, read by request callbacks: only its requests may change
  // the error alert, so a request settling in a background chat can't hide or replace it.
  const currentChatKeyRef = useRef(chatKey);
  useEffect(() => {
    currentChatKeyRef.current = chatKey;
  }, [chatKey]);
  const isLatestRequest = (params: {chatKey: SeerExplorerRunId; requestId: string}) =>
    latestRequestIdByChatRef.current.get(params.chatKey) === params.requestId;
  const isCurrentChat = (params: {chatKey: SeerExplorerRunId}) =>
    currentChatKeyRef.current === params.chatKey;
  const forgetSettledRequest = (params: {
    chatKey: SeerExplorerRunId;
    requestId: string;
  }) => {
    if (isLatestRequest(params)) {
      latestRequestIdByChatRef.current.delete(params.chatKey);
    }
  };

  /**
   * Optimistically marks the session as processing (prevents isPolling flicker on a new
   * message) and returns the previous and optimistic data so a failed request can roll it
   * back.
   */
  const markSessionProcessing = useCallback(
    (orgSlugParam: string, runIdParam: SeerExplorerRunId | null) => {
      if (runIdParam === null) {
        // API data is disabled for null runId (new runs).
        return {previousData: undefined, optimisticData: undefined};
      }
      const queryKey = makeSeerExplorerQueryKey(orgSlugParam, runIdParam);
      const previousData = queryClient.getQueryData(queryKey)?.json;
      const optimisticData = queryClient.setQueryData(queryKey, prev =>
        prev?.json.session
          ? {
              ...prev,
              json: {
                ...prev.json,
                session: {
                  ...prev.json.session,
                  failure_reason: null,
                  status: 'processing' as const,
                  updated_at: new Date().toISOString(),
                },
              },
            }
          : prev
      )?.json;
      return {previousData, optimisticData};
    },
    [queryClient]
  );

  /**
   * Restores the session data captured by `markSessionProcessing`, but only while the cache
   * still holds that optimistic write. If polling or a refetch has since stored fresher server
   * data, keep it rather than rolling back to the older snapshot.
   */
  const restoreSessionData = useCallback(
    (
      orgSlugParam: string,
      runIdParam: SeerExplorerRunId | null,
      snapshot: SessionSnapshot | undefined
    ) => {
      if (runIdParam === null || !snapshot?.previousData) {
        return;
      }
      const queryKey = makeSeerExplorerQueryKey(orgSlugParam, runIdParam);
      if (queryClient.getQueryData(queryKey)?.json !== snapshot.optimisticData) {
        return;
      }
      const previousData = snapshot.previousData;
      queryClient.setQueryData(queryKey, prev => ({
        ...prev,
        headers: prev?.headers ?? {},
        json: previousData,
      }));
    },
    [queryClient]
  );

  // Queries and mutations
  const {mutate: interruptRunMutate} = useMutation<
    SeerExplorerUpdateResponse,
    RequestError,
    {orgSlug: string; runId: SeerExplorerRunId | null}
  >({
    mutationFn: async params => {
      return fetchMutation({
        url: makeExplorerUpdateUrl(params.orgSlug, params.runId),
        method: 'POST',
        data: {payload: {type: 'interrupt'}},
      });
    },
    onError: () => {
      toast.error('Failed to interrupt');
    },
  });

  const {mutate: sendMessageMutate} = useMutation<
    SeerExplorerChatResponse,
    RequestError,
    {
      chatKey: SeerExplorerRunId;
      chatPrompt: ChatPrompt | null;
      insertIndex: number | undefined;
      /** The model and effort a new chat starts on, or that replace a chat's retired ones. */
      modelSelection: SeerModelSelection | undefined;
      orgSlug: string;
      pageLocation: LLMContextLocation | undefined;
      pageName: string;
      /** The pending prompt this send took from chat state, put back if it fails. */
      pendingChatPrompt: ChatPrompt | null;
      query: string;
      referrer: SeerExplorerChatReferrer | undefined;
      requestId: string;
      retryBlockId: string | undefined;
      retryInputRevision: number | null | undefined;
      runId: SeerExplorerRunId | null;
      screenshot: string | undefined;
      sentAt: string[];
      sentMessage: SentMessage;
    },
    SessionSnapshot
  >({
    mutationKey: SEND_MESSAGE_MUTATION_KEY,
    onMutate: params => {
      setHasSentInterrupt(false);
      latestRequestIdByChatRef.current.set(params.chatKey, params.requestId);
      return markSessionProcessing(params.orgSlug, params.runId);
    },
    mutationFn: async params => {
      const {url} = parseQueryKey(makeSeerExplorerQueryKey(params.orgSlug, params.runId));
      return fetchMutation({
        url,
        method: 'POST',
        data: {
          query: params.query,
          insert_index: params.insertIndex,
          retry_block_id: params.retryBlockId,
          retry_input_revision: params.retryInputRevision,
          on_page_context: params.screenshot,
          page_name: params.pageName,
          page_location: params.pageLocation,
          sent_at: params.sentAt,
          chat_prompt: params.chatPrompt?.text,
          chat_prompt_context: params.chatPrompt?.context,
          model_selection: params.modelSelection,
          referrer: params.referrer,
        },
      });
    },
    onSuccess: async (response, params) => {
      if (isLatestRequest(params) && isCurrentChat(params)) {
        setRequestError(null);
      }
      if (params.runId === null) {
        // Tracked once the run exists, so a failed send and its resend count once.
        trackAnalytics('seer.explorer.session_created', {
          referrer: params.pageName,
          entry_point: params.referrer,
          surface: 'global_panel',
          organization,
        });
        // Prefer the UUID; fall back to the numeric run_id for legacy runs.
        const createdRunId = response.sentry_run_id ?? response.run_id;
        setCreatedChat({runId: createdRunId, selection: params.modelSelection});
        dispatch({
          type: 'set created run id',
          payload: createdRunId,
          newChatId: String(params.chatKey),
        });
        if (firstSendsToStop.delete(params.requestId)) {
          interruptRunMutate({orgSlug: params.orgSlug, runId: createdRunId});
        }
      } else {
        // Stay pending until the refetch lands. A poll that ran before the server saved the
        // message may have stored a finished session; ending the send before fresh data
        // arrives would drop the optimistic message until then.
        await queryClient.invalidateQueries({
          queryKey: makeSeerExplorerQueryKey(params.orgSlug, params.runId),
        });
      }
    },
    onError: (error, params, context) => {
      // A later send (possibly in another conversation) may own the optimistic blocks now.
      setLastSentMessage(prev => (prev?.requestId === params.requestId ? null : prev));
      if (firstSendsToStop.delete(params.requestId) && isCurrentChat(params)) {
        setHasSentInterrupt(false);
      }
      if (!isLatestRequest(params)) {
        return;
      }
      // Keep the existing conversation: roll back the optimistic status and drop the
      // optimistic user/loading blocks. The UI surfaces the failure and restores the draft.
      restoreSessionData(params.orgSlug, params.runId, context);
      // The model or effort we sent may have left seer.chat.models since we cached it.
      if (error.status === 400 && error.responseJSON?.model_selection) {
        invalidateSeerModelQueries(queryClient, params.orgSlug);
        // A started chat sends the successor its cached state named, which may be gone too.
        if (params.runId !== null) {
          queryClient.invalidateQueries({
            queryKey: makeSeerExplorerQueryKey(params.orgSlug, params.runId),
          });
        }
      }
      if (error.status === 409) {
        queryClient.invalidateQueries({
          queryKey: makeSeerExplorerQueryKey(params.orgSlug, params.runId),
        });
        if (params.retryBlockId) {
          toast.error(t("This message can't be retried. Check the latest messages."));
          return;
        }
      }
      if (isCurrentChat(params)) {
        const denialReason = error.responseJSON?.denialReason;
        setRequestError({
          chatKey: params.chatKey,
          query: params.query,
          chatPrompt: params.pendingChatPrompt ?? undefined,
          // A question put back above the composer carries its own referrer.
          referrer: params.pendingChatPrompt ? undefined : params.referrer,
          isOutOfCredits: error.status === 402,
          creditDenialReason:
            denialReason === 'not_enough_credits' || denialReason === 'daily_cap_exceeded'
              ? denialReason
              : undefined,
        });
      }
    },
    onSettled: (_data, _error, params) => {
      forgetSettledRequest(params);
    },
  });

  const {mutate: userInputMutate} = useMutation<
    SeerExplorerUpdateResponse,
    RequestError,
    {
      chatKey: SeerExplorerRunId;
      inputId: string;
      orgSlug: string;
      requestId: string;
      runId: SeerExplorerRunId | null;
      responseData?: Record<string, unknown>;
    },
    SessionSnapshot
  >({
    mutationKey: ANSWER_PROMPT_MUTATION_KEY,
    onMutate: params => {
      setHasSentInterrupt(false);
      latestRequestIdByChatRef.current.set(params.chatKey, params.requestId);
      return markSessionProcessing(params.orgSlug, params.runId);
    },
    mutationFn: async params => {
      return fetchMutation({
        url: makeExplorerUpdateUrl(params.orgSlug, params.runId),
        method: 'POST',
        data: {
          payload: {
            type: 'user_input_response',
            input_id: params.inputId,
            response_data: params.responseData,
          },
        },
      });
    },
    onSuccess: async (_, params) => {
      if (isLatestRequest(params) && isCurrentChat(params)) {
        setRequestError(null);
      }
      await queryClient.invalidateQueries({
        queryKey: makeSeerExplorerQueryKey(params.orgSlug, params.runId),
      });
    },
    onError: async (error, params, context) => {
      if (!isLatestRequest(params)) {
        return;
      }
      if (isInputNotPendingError(error)) {
        // Another answer (say, from a second tab) got there first, so the run has moved on. Show
        // where it is now instead of asking again, and drop the alert from any earlier failed
        // answer, since that failure no longer applies.
        if (isCurrentChat(params)) {
          setRequestError(null);
        }
        await queryClient.invalidateQueries({
          queryKey: makeSeerExplorerQueryKey(params.orgSlug, params.runId),
        });
        return;
      }
      // Keep the existing conversation and pending input so the user can answer again.
      restoreSessionData(params.orgSlug, params.runId, context);
      if (isCurrentChat(params)) {
        setRequestError({chatKey: params.chatKey});
      }
    },
    onSettled: (_data, _error, params) => {
      forgetSettledRequest(params);
    },
  });

  // The error belongs to the conversation it happened in. Clear it whenever the run
  // changes, however that happens (history, new chat, deep link, drawer open).
  const [requestErrorChatKey, setRequestErrorChatKey] = useState(chatKey);
  if (requestErrorChatKey !== chatKey) {
    setRequestErrorChatKey(chatKey);
    setRequestError(null);
  }

  const currentRequestError = useMemo<{
    chatPrompt?: ChatPrompt;
    creditDenialReason?: SeerCreditDenialReason;
    isOutOfCredits?: boolean;
    query?: string;
    referrer?: SeerExplorerChatReferrer;
  } | null>(
    () =>
      requestError?.chatKey === chatKey
        ? {
            query: requestError.query,
            chatPrompt: requestError.chatPrompt,
            referrer: requestError.referrer,
            creditDenialReason: requestError.creditDenialReason,
            isOutOfCredits: requestError.isOutOfCredits,
          }
        : null,
    [requestError, chatKey]
  );

  const pollingState = runId === null ? undefined : chatStates[runId]?.polling;
  const isPolling = pollingState === 'polling' || pollingState === 'polling-with-backoff';
  const isTimedOut = pollingState === 'timed-out';
  const messageInFlight = useMessageInFlight();
  const isSendingToCurrentChat = useIsSendingToSeerChat();
  const isBusy = useIsSeerChatBusy();

  const {
    data: apiData,
    isError,
    error: apiError,
  } = useQuery({
    ...seerExplorerApiOptions(orgSlug || '', runId),
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
    enabled:
      !!runId && !isHarnessConversationId(runId) && isSeerExplorerEnabled(organization),
  });
  const errorStatusCode = apiError instanceof RequestError ? apiError.status : undefined;

  const isCreatedChat = runId !== null && runId === createdChat?.runId;
  const runSelection = apiData?.session?.model_selection;
  const chatModelSelection = useChatModelSelection({
    runId,
    runIsChat: apiData?.is_chat ?? (isCreatedChat ? true : undefined),
    runSelection:
      runSelection === undefined && isCreatedChat ? createdChat.selection : runSelection,
    runSelectionReplaced: apiData?.model_selection_replaced,
    // Another chat's message on its way doesn't lock a new chat's model.
    isSending: runId === null && isSendingToCurrentChat,
  });
  const sentModelSelection = chatModelSelection?.sentSelection;

  /** Switches to a different run and fetches its latest state. */
  const switchToRun = useCallback(
    (newRunId: SeerExplorerRunId | null) => {
      if (newRunId !== null && newRunId === runId) {
        return;
      }

      // Set the new run ID and clear previous request states
      dispatch({type: 'set run id', payload: newRunId});
      setLastSentMessage(null);
      setHasSentInterrupt(false);

      // Invalidate the query to force a fresh fetch
      if (orgSlug && newRunId !== null) {
        queryClient.invalidateQueries({
          queryKey: makeSeerExplorerQueryKey(orgSlug, newRunId),
        });
      }
    },
    [orgSlug, queryClient, runId, dispatch]
  );

  /** Resets the hook state. The session isn't actually created until the user sends a message. */
  const startNewSession = useCallback(() => {
    switchToRun(null);
  }, [switchToRun]);

  const sendMessage = useCallback(
    (
      query: string,
      retry?: {blockId: string; insertIndex: number; inputRevision?: number | null},
      explicitRunId?: SeerExplorerRunId | null,
      explicitChatPrompt?: ChatPrompt | null,
      referrer?: SeerExplorerChatReferrer
    ) => {
      if (!orgSlug) {
        return;
      }

      // explicitRunId: undefined = use current runId, null = force new run, number = use that run
      const effectiveRunId = explicitRunId === undefined ? runId : explicitRunId;

      // explicitChatPrompt: undefined = the pending question, which moves to the optimistic
      // block now and back to chat state if the send fails; retry passes the one it answered.
      const usesPendingChatPrompt = explicitChatPrompt === undefined;
      const chatPrompt: ChatPrompt | null = usesPendingChatPrompt
        ? pendingChatPrompt
        : explicitChatPrompt;
      // A retry answers a pending question only if it's the same one; any other stays pending.
      if (
        pendingChatPrompt &&
        (usesPendingChatPrompt || pendingChatPrompt.text === explicitChatPrompt?.text)
      ) {
        dispatch({type: 'set chat prompt', payload: null});
      }

      // A forwarded query names its entry point; a reply to an "Ask Seer" question carries it.
      const entryPoint = referrer ?? chatPrompt?.referrer;

      const pageName = getPageReferrer();

      const {snapshot, screenshot} = capturePageContext({
        route: pageName,
        allowStructured: true,
      });

      trackAnalytics('seer.explorer.message_sent', {
        referrer: pageName,
        surface: 'global_panel',
        organization,
      });

      const blocks = apiData?.session?.blocks || [];

      // Pick a random placeholder for the next loading block, so it's deterministic per user message
      const texts = getOptimisticAssistantTexts();
      const placeholderContent = texts[Math.floor(Math.random() * texts.length)]!;

      // Update lastSentMessage for optimistic UI
      const requestId = uniqueId();
      const sentMessage: SentMessage = {
        requestId,
        query,
        chatPrompt,
        insertIndex: effectiveRunId === null ? 0 : retry?.insertIndex,
        knownBlockIds: new Set(blocks.map(block => block.id)),
        loadingPlaceholderContent: placeholderContent,
        sentAt: new Date().toISOString(),
      };
      setLastSentMessage(sentMessage);

      let sendChatKey: SeerExplorerRunId = effectiveRunId ?? newChatId;
      if (explicitRunId === null) {
        const nextChatId = uniqueId();
        dispatch({type: 'set run id', payload: null, newChatId: nextChatId});
        sendChatKey = nextChatId;
      }

      // Send POST request
      sendMessageMutate({
        chatKey: sendChatKey,
        sentMessage,
        query,
        // Only a new run records where it started.
        referrer: effectiveRunId === null ? entryPoint : undefined,
        chatPrompt,
        pendingChatPrompt: usesPendingChatPrompt ? pendingChatPrompt : null,
        requestId,
        insertIndex: retry?.insertIndex,
        retryBlockId: retry?.blockId,
        retryInputRevision: retry?.inputRevision,
        runId: effectiveRunId,
        modelSelection: effectiveRunId === runId ? sentModelSelection : undefined,
        orgSlug,
        pageName,
        pageLocation: snapshot?.location,
        // Local time first, then the same instant in UTC. Both are display strings
        // the agent reads directly — nothing downstream parses them, so the zone
        // name travels in the string (RFC 9557) rather than as a separate field.
        //
        // The offset and the bracketed name must come from one source: ConfigStore
        // calls moment.tz.setDefault with the account timezone preference, so a bare
        // moment() would render that offset while the browser reported a different
        // name. useTimezone() is that single source (preference, else browser).
        sentAt: [
          `${moment().tz(timezone).format()}[${timezone}]`,
          moment().utc().format(),
        ],
        screenshot,
      });
    },
    [
      orgSlug,
      runId,
      newChatId,
      apiData,
      capturePageContext,
      sentModelSelection,
      dispatch,
      getPageReferrer,
      organization,
      pendingChatPrompt,
      sendMessageMutate,
      setLastSentMessage,
      timezone,
    ]
  );

  const interruptRun = useCallback(() => {
    if (!orgSlug) {
      return;
    }
    if (runId === null) {
      if (messageInFlight) {
        firstSendsToStop.add(messageInFlight.requestId);
        setHasSentInterrupt(true);
      }
      return;
    }
    setHasSentInterrupt(true);
    interruptRunMutate({orgSlug, runId});
  }, [orgSlug, runId, interruptRunMutate, messageInFlight]);

  const respondToUserInput = useCallback(
    (
      inputId: string,
      responseData?: Record<string, unknown>,
      options?: RespondToUserInputOptions
    ) => {
      if (!orgSlug || !runId) {
        return;
      }
      userInputMutate(
        {inputId, responseData, orgSlug, runId, chatKey: runId, requestId: uniqueId()},
        {
          onError: error => {
            if (!isInputNotPendingError(error)) {
              options?.onError?.();
            }
          },
        }
      );
    },
    [orgSlug, runId, userInputMutate]
  );

  // Detect PR creation errors and show error messages
  useEffect(() => {
    const currentPRStates = apiData?.session?.repo_pr_states ?? {};
    const previousPRStates = previousPRStatesRef.current;

    // Check each repo for errors
    for (const [repoName, currentState] of Object.entries(currentPRStates)) {
      const previousState = previousPRStates[repoName];

      // Detect transition from 'creating' to 'error'
      if (
        previousState?.pr_creation_status === 'creating' &&
        currentState.pr_creation_status === 'error' &&
        currentState.pr_creation_error
      ) {
        toast.error(
          isOutOfCreditsPRState(currentState)
            ? getRefusedPRMessage(currentState, currentState.credit_denial_reason)
            : (currentState.pr_creation_error ?? 'Failed to create PR')
        );
      }
    }

    previousPRStatesRef.current = currentPRStates;
  }, [apiData?.session?.repo_pr_states]);

  const rawSessionData = useMemo(() => {
    const session = apiData?.session ?? null;
    if (!session) {
      return null;
    }
    const status =
      isSendingToCurrentChat && session.status === 'awaiting_user_input'
        ? ('processing' as const)
        : session.status;
    return {...session, status, blocks: normalizeBlocks(session.blocks ?? [])};
  }, [apiData?.session, isSendingToCurrentChat]);

  // A session that comes back with `status: 'error'` and no blocks failed server-side
  // before anything was rendered. Nothing is left to display, so treat it as a failure
  // to load the conversation instead of falling through to the default empty state,
  // which is indistinguishable from an idle new chat.
  const hasSessionLoadError =
    runId !== null &&
    rawSessionData?.status === 'error' &&
    rawSessionData.blocks.length === 0;

  // Append optimistic blocks to session data while polling, enabling a more responsive UI with loading placeholders.
  const processedSessionData = useMemo(() => {
    const sentMessage = messageInFlight ?? lastSentMessage;
    const awaitingResponse =
      isSendingToCurrentChat ||
      (runId !== null && rawSessionData === null) ||
      (rawSessionData?.status === 'processing' && !isTimedOut);
    if (!isPolling && !awaitingResponse) {
      // filter out incomplete loading blocks (can happen on timeout)
      return rawSessionData === null
        ? null
        : {
            ...rawSessionData,
            blocks: rawSessionData?.blocks?.filter(b => !b.loading) ?? [],
          };
    }

    if (sentMessage === null) {
      return rawSessionData;
    }

    const serverBlocks = rawSessionData?.blocks || [];

    const {
      insertIndex,
      query: userQuery,
      chatPrompt,
      knownBlockIds,
      loadingPlaceholderContent,
      sentAt,
    } = sentMessage;

    // Hydrated state - don't apply optimistic blocks once the server has persisted
    // the last user query and at least one assistant response.
    const savedIndex = serverBlocks.findLastIndex(
      b =>
        b.message.role === 'user' &&
        b.message.content === userQuery.trim() &&
        !knownBlockIds.has(b.id)
    );
    const serverHasResponse =
      savedIndex !== -1 &&
      serverBlocks
        .slice(savedIndex + 1)
        .some(b => b.message.role === 'assistant' || b.message.role === 'tool_use');

    if (serverHasResponse) {
      return rawSessionData;
    }

    const optimisticIndex =
      savedIndex === -1 ? (insertIndex ?? serverBlocks.length) : savedIndex;

    // Apply optimistic blocks with optimisticIndex truncation
    const optimisticUserBlock: Block = {
      id: `user-${optimisticIndex}-optimistic`,
      message: {
        role: 'user',
        content: userQuery,
        metadata: chatPrompt ? toChatPromptMetadata(chatPrompt) : undefined,
      },
      timestamp: sentAt,
      loading: false,
    };

    const optimisticThinkingBlock: Block = {
      id: `loading-${optimisticIndex + 1}-optimistic`,
      message: {role: 'assistant', content: loadingPlaceholderContent},
      timestamp: sentAt,
      loading: true,
    };

    const visibleBlocks = [
      ...serverBlocks.slice(0, optimisticIndex).filter(b => !b.loading),
      optimisticUserBlock,
      optimisticThinkingBlock,
    ];

    const baseSession = rawSessionData ?? {
      blocks: [],
      status: 'processing' as const,
      // oxlint-disable-next-line react/purity -- The optimistic session stays fresh until the server returns one.
      updated_at: new Date().toISOString(),
    };

    return {...baseSession, blocks: visibleBlocks};
  }, [
    rawSessionData,
    runId,
    lastSentMessage,
    messageInFlight,
    isPolling,
    isSendingToCurrentChat,
    isTimedOut,
  ]);

  return {
    sessionData: processedSessionData,
    /** Whether the existing run has returned enough data to classify its billing state. */
    hasLoadedSession: runId === null || apiData !== undefined,
    featureId: apiData?.feature_id ?? null,
    billingFeature: apiData?.billing_feature ?? null,
    ownerOnly: apiData?.owner_only ?? true,
    isBusy,
    isError,
    /** The session itself came back errored with nothing to render. */
    hasSessionLoadError,
    errorStatusCode,
    isTimedOut: isTimedOut && !isSendingToCurrentChat,
    sendMessage,
    /** Set when the last chat message or user-input response failed, until a later request succeeds. */
    requestError: currentRequestError,
    runId,
    /** Switches to a different run and fetches its latest state. */
    switchToRun,
    /** Resets the run id, blocks, and other state. The new session isn't actually created until the user sends a message. */
    startNewSession,
    interruptRun,
    hasSentInterrupt,
    respondToUserInput,
    /** The chat's model and effort, and the picker's state. Null without token billing. */
    chatModelSelection,
  };
};
