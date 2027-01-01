import {useCallback, useMemo, useRef, useState} from 'react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {SeerExplorerChatReferrer} from 'sentry/types/seerExplorer';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {uniqueId} from 'sentry/utils/guid';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import type {SeerCreditDenialReason} from 'sentry/utils/seer/useSeerCreditCheck';
import {useOrganization} from 'sentry/utils/useOrganization';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {Block, SeerExplorerRunId, ToolResult} from 'sentry/views/seerExplorer/types';
import {isHarnessConversationId, usePageReferrer} from 'sentry/views/seerExplorer/utils';

import type {useSeerExplorer} from './useSeerExplorer';

// Minimal adaptor to convert Seer chat to work on harness v2 `chat` agent by providing a
// `useSeerExplorer` shaped interface.

const AGENT = 'chat';
const POLL_INTERVAL = 1000;
// TODO: Switch to long-polling when available.
const IDLE_POLL_INTERVAL = 3000;
// The agent answers by calling its output tool with `{answer: string}`.
const OUTPUT_TOOL = 'final_result';

type ContentPart =
  | {text: string; type: 'text'}
  | {arguments: Record<string, unknown>; id: string; name: string; type: 'tool_call'}
  | {
      outcome: 'success' | 'failed' | 'denied' | 'interrupted';
      text: string;
      toolCallId: string;
      toolName: string;
      type: 'tool_result';
    };

interface HarnessMessage {
  content: ContentPart[];
  dateCreated: string;
  id: string;
  role: 'user' | 'assistant' | 'tool';
  status: 'queued' | 'stored';
  actor?: {actorId: number | null; type: string} | null;
}

type RunErrorCode = 'limit_exceeded' | 'execution_error' | 'configuration_error';

// How the latest run finished. Seer only sends one while nothing has been logged since it.
type RunFinishedEvent =
  | {id: string; type: 'run_completed'}
  | {errorCode: RunErrorCode | null; id: string; type: 'run_failed'}
  | {id: string; type: 'run_cancelled'};

interface MessagesPage {
  messages: HarnessMessage[];
  queuedMessages: Array<HarnessMessage | {kind: 'cancel'}>;
  events?: RunFinishedEvent[];
}

/** A message being posted, shown until the post settles and polling takes over. */
interface PendingMessage {
  conversationId: string | null;
  id: string;
  /** The chat it was sent in, which stays the same when its conversation is created. */
  newChatId: string;
  /** The page it was sent from, for analytics. */
  pageName: string;
  query: string;
  /** The UI entry point that started the chat. Only set on the message that creates it. */
  referrer: SeerExplorerChatReferrer | undefined;
  sentAt: string;
}

interface SendResponse {
  conversation?: {id: string};
}

const messagesApiOptions = (orgSlug: string, conversationId: string) =>
  apiOptions.as<MessagesPage>()(
    '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
    {
      path: {organizationIdOrSlug: orgSlug, agent: AGENT, conversationId},
      query: {limit: 200},
      staleTime: 0,
    }
  );

function textOf(content: ContentPart[]) {
  return content
    .filter(part => part.type === 'text')
    .map(part => part.text)
    .join('\n\n');
}

function isQueuedMessage(entry: MessagesPage['queuedMessages'][number]) {
  return 'role' in entry;
}

/** The latest run's outcome, unless queued input will start another run. */
function finishedRun(page: MessagesPage) {
  return page.queuedMessages.length === 0 ? page.events?.at(-1) : undefined;
}

function runFailureText(event: RunFinishedEvent) {
  if (event.type !== 'run_failed') {
    return null;
  }
  return event.errorCode === 'limit_exceeded'
    ? t('Seer reached its step limit before it could answer. Try a narrower question.')
    : t('Seer ran into an error and could not answer. Try again.');
}

function toBlocks(messages: HarnessMessage[]): Block[] {
  const blocks: Block[] = [];
  const blockByToolCall = new Map<string, Block>();

  for (const message of messages) {
    if (message.role === 'user') {
      blocks.push({
        id: message.id,
        timestamp: message.dateCreated,
        message: {role: 'user', content: textOf(message.content)},
      });
      continue;
    }

    if (message.role === 'tool') {
      for (const part of message.content) {
        if (part.type !== 'tool_result' || part.toolName === OUTPUT_TOOL) {
          continue;
        }
        const block = blockByToolCall.get(part.toolCallId);
        if (!block) {
          continue;
        }
        const result: ToolResult = {
          content: part.text,
          tool_call_function: part.toolName,
          tool_call_id: part.toolCallId,
        };
        block.tool_results = [...(block.tool_results ?? []), result];
        // Explorer reads a call's failure from the link at its result's index.
        block.tool_links = [
          ...(block.tool_links ?? []),
          part.outcome === 'success'
            ? null
            : {kind: part.toolName, params: {is_error: true}},
        ];
      }
      continue;
    }

    const text = textOf(message.content);
    const calls = message.content.filter(part => part.type === 'tool_call');
    const answer = calls.find(call => call.name === OUTPUT_TOOL)?.arguments.answer;
    const toolCalls = calls.filter(call => call.name !== OUTPUT_TOOL);

    if (toolCalls.length) {
      const block: Block = {
        id: message.id,
        timestamp: message.dateCreated,
        message: {
          role: 'tool_use',
          content: text || null,
          tool_calls: toolCalls.map(call => ({
            id: call.id,
            function: call.name,
            args: JSON.stringify(call.arguments),
          })),
        },
      };
      toolCalls.forEach(call => blockByToolCall.set(call.id, block));
      blocks.push(block);
    } else if (text) {
      blocks.push({
        id: message.id,
        timestamp: message.dateCreated,
        message: {role: 'assistant', content: text},
      });
    }

    if (typeof answer === 'string') {
      blocks.push({
        id: `${message.id}-answer`,
        timestamp: message.dateCreated,
        message: {role: 'assistant', content: answer},
      });
    }
  }
  return blocks;
}

export function useSeerHarnessV2Chat(): ReturnType<typeof useSeerExplorer> {
  const queryClient = useQueryClient();
  const organization = useOrganization({allowNull: true});
  const orgSlug = organization?.slug ?? '';

  // Share Explorer's run id, so deep links and session switching reach the conversation.
  const {runId, newChatId, chatPrompt} = useSeerExplorerChatState();
  const {getPageReferrer} = usePageReferrer();
  const dispatch = useSeerExplorerChatDispatch();
  const conversationId = runId === null ? null : String(runId);
  const setConversationId = useCallback(
    (id: string | null, chatId?: string) =>
      dispatch({type: 'set run id', payload: id, ...(chatId && {newChatId: chatId})}),
    [dispatch]
  );
  const [pending, setPending] = useState<PendingMessage[]>([]);
  // A ref, so a second send in the same tick sees the first create.
  const isCreating = useRef(false);
  const [hasSentInterrupt, setHasSentInterrupt] = useState(false);
  const {
    data,
    isError,
    error: pollError,
  } = useQuery({
    ...messagesApiOptions(orgSlug, conversationId ?? ''),
    retry: false,
    enabled:
      !!conversationId &&
      isHarnessConversationId(conversationId) &&
      !!orgSlug &&
      !!organization?.features.includes('use-harness-v2-for-ask-seer'),
    refetchInterval: query => {
      const page = query.state.data?.json;
      if (!page) {
        return query.state.status === 'error' ? false : POLL_INTERVAL;
      }
      // A failed refetch keeps the last page, so keep polling through it.
      return finishedRun(page) ? IDLE_POLL_INTERVAL : POLL_INTERVAL;
    },
  });

  const [requestError, setRequestError] = useState<{
    conversationId: string | null;
    query: string;
    creditDenialReason?: SeerCreditDenialReason;
    isOutOfCredits?: boolean;
    referrer?: SeerExplorerChatReferrer;
  } | null>(null);
  // A failed send belongs to the conversation it was for, and is forgotten on leaving it.
  const [requestErrorConversationId, setRequestErrorConversationId] =
    useState(conversationId);
  if (requestErrorConversationId !== conversationId) {
    setRequestErrorConversationId(conversationId);
    setRequestError(null);
  }
  const currentRequestError = useMemo(
    () =>
      requestError?.conversationId === conversationId
        ? {
            query: requestError.query,
            referrer: requestError.referrer,
            creditDenialReason: requestError.creditDenialReason,
            isOutOfCredits: requestError.isOutOfCredits,
          }
        : null,
    [requestError, conversationId]
  );

  const {mutate} = useMutation<SendResponse, RequestError, PendingMessage>({
    mutationFn: ({query, conversationId: targetId}) => {
      const content = [{type: 'text', text: query}];
      const options = {headers: {'Idempotency-Key': uniqueId()}};
      if (targetId) {
        return fetchMutation<SendResponse>({
          url: getApiUrl(
            '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
            {
              path: {
                organizationIdOrSlug: orgSlug,
                agent: AGENT,
                conversationId: targetId,
              },
            }
          ),
          method: 'POST',
          options,
          data: {content},
        });
      }
      return fetchMutation<SendResponse>({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/agents/$agent/conversations/',
          {path: {organizationIdOrSlug: orgSlug, agent: AGENT}}
        ),
        method: 'POST',
        options,
        data: {title: query.slice(0, 255), message: {content}},
      });
    },
    // The pending message shows until this settles, so load the message it was sent in first.
    onSuccess: async (response, sent) => {
      const {conversationId: targetId, newChatId: sentChatId} = sent;
      setRequestError(null);
      if (response.conversation) {
        // The conversations API has no referrer field, so only analytics records it.
        trackAnalytics('seer.explorer.session_created', {
          referrer: sent.pageName,
          entry_point: sent.referrer,
          surface: 'global_panel',
          organization,
        });
        await queryClient.prefetchQuery(
          messagesApiOptions(orgSlug, response.conversation.id)
        );
        setConversationId(response.conversation.id, sentChatId);
      } else if (targetId) {
        await queryClient.invalidateQueries({
          queryKey: messagesApiOptions(orgSlug, targetId).queryKey,
        });
      }
    },
    onError: (error, sent) => {
      // The drawer shows an alert, or the credits notice, and puts the query back in the composer.
      const denialReason = error.responseJSON?.denialReason;
      setRequestError({
        conversationId: sent.conversationId,
        query: sent.query,
        referrer: sent.referrer,
        isOutOfCredits: error.status === 402,
        creditDenialReason:
          denialReason === 'not_enough_credits' || denialReason === 'daily_cap_exceeded'
            ? denialReason
            : undefined,
      });
    },
    onSettled: (_response, _error, sent) => {
      if (sent.conversationId === null) {
        isCreating.current = false;
      }
      setPending(current => current.filter(message => message.id !== sent.id));
    },
  });

  const messages = useMemo(() => data?.messages ?? [], [data]);
  const queued = (data?.queuedMessages ?? []).filter(isQueuedMessage);
  const finished = data ? finishedRun(data) : undefined;
  const visiblePending = useMemo(
    () => pending.filter(message => message.conversationId === conversationId),
    [pending, conversationId]
  );
  // Nothing to show and no run to wait for: the drawer reports the failed request instead.
  const loadFailed = isError && !data;
  const isProcessing =
    visiblePending.length > 0 || (!!conversationId && !finished && !loadFailed);

  const sessionData = useMemo(() => {
    if (!conversationId && visiblePending.length === 0) {
      return null;
    }
    const history = [...messages, ...queued];
    const lastActivity =
      history.at(-1)?.dateCreated ?? visiblePending.at(-1)?.sentAt ?? '';
    const blocks = toBlocks(messages);
    const failure = finished && runFailureText(finished);
    if (failure) {
      blocks.push({
        id: finished.id,
        timestamp: lastActivity,
        message: {role: 'assistant', content: failure},
      });
    }
    if (isProcessing) {
      blocks.push({
        id: 'pending-assistant',
        timestamp: lastActivity,
        message: {role: 'assistant', content: null},
        loading: true,
      });
    }
    // Queued messages wait below the run in progress.
    blocks.push(...toBlocks(queued));
    blocks.push(
      ...visiblePending.map(message => ({
        id: `pending-user-${message.id}`,
        timestamp: message.sentAt,
        message: {role: 'user' as const, content: message.query},
      }))
    );
    return {
      status: isProcessing ? ('processing' as const) : ('completed' as const),
      updated_at: lastActivity,
      blocks,
    };
  }, [conversationId, visiblePending, messages, queued, isProcessing, finished]);

  // TODO: Explorer's retry options (`_retry`) are ignored.
  const sendMessage = useCallback(
    (
      query: string,
      _retry?: unknown,
      explicitRunId?: SeerExplorerRunId | null,
      _explicitChatPrompt?: unknown,
      referrer?: SeerExplorerChatReferrer
    ) => {
      if (!orgSlug) {
        return;
      }
      // An explicit null run id asks for a new chat, so don't post into the open one.
      const targetId = explicitRunId === null ? null : conversationId;
      let sentChatId = newChatId;
      if (targetId === null) {
        // Until the new conversation's id is known, another send would create a second one.
        if (isCreating.current) {
          return;
        }
        isCreating.current = true;
        if (conversationId !== null) {
          sentChatId = uniqueId();
          setConversationId(null, sentChatId);
        }
      }
      const message: PendingMessage = {
        id: uniqueId(),
        conversationId: targetId,
        newChatId: sentChatId,
        pageName: getPageReferrer(),
        query,
        // A reply to an "Ask Seer" question carries the question's entry point.
        referrer: targetId === null ? (referrer ?? chatPrompt?.referrer) : undefined,
        sentAt: new Date().toISOString(),
      };
      setPending(current => [...current, message]);
      setHasSentInterrupt(false);
      mutate(message);
    },
    [
      mutate,
      orgSlug,
      conversationId,
      newChatId,
      setConversationId,
      chatPrompt,
      getPageReferrer,
    ]
  );

  const switchToRun = useCallback(
    (newRunId: SeerExplorerRunId | null) => {
      setConversationId(newRunId === null ? null : String(newRunId));
      setHasSentInterrupt(false);
    },
    [setConversationId]
  );

  const startNewSession = useCallback(() => switchToRun(null), [switchToRun]);

  const interruptRun = useCallback(() => {
    if (!conversationId) {
      return;
    }
    setHasSentInterrupt(true);
    fetchMutation({
      url: getApiUrl(
        '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/cancel/',
        {path: {organizationIdOrSlug: orgSlug, agent: AGENT, conversationId}}
      ),
      method: 'POST',
      options: {headers: {'Idempotency-Key': uniqueId()}},
      data: {},
    }).catch(() => {
      setHasSentInterrupt(false);
      toast.error(t('Seer could not be interrupted. Try again.'));
    });
  }, [conversationId, orgSlug]);

  return {
    sessionData,
    hasLoadedSession: conversationId === null || data !== undefined,
    // Historically we read these from the harness v1 run state.
    // So far harness v2 leaves billing to the agent definition in Seer
    // so the UI does not have the billingFeature or featureId directly
    // available.
    featureId: null,
    billingFeature: null,
    // Harness v2 conversations are shared and handle multiplayer
    // natively.
    ownerOnly: false,
    isBusy: isProcessing,
    isError,
    // useSeerExplorer sets this for a run that loaded but failed before
    // rendering anything. We can't reach this failure state in harness v2:
    // We can fail to create a conversation in which case you get sent
    // back to the initial state (with the message back in the composer)
    // with an error message (or the 402 'no credits' state). If the create
    // succeeds we have at least one message and errors show either via:
    // - isError (404, 403, 500 etc)
    // - a run_failed event (for inline errors like timeouts etc)
    hasSessionLoadError: false,
    errorStatusCode: pollError instanceof RequestError ? pollError.status : undefined,
    // TODO: Detect a run that stops making progress.
    isTimedOut: false,
    sendMessage,
    requestError: currentRequestError,
    runId: conversationId,
    switchToRun,
    startNewSession,
    interruptRun,
    hasSentInterrupt,
    // TODO: Harness v2 has no user-input requests or model selection yet.
    respondToUserInput: () => {},
    chatModelSelection: null,
  };
}
