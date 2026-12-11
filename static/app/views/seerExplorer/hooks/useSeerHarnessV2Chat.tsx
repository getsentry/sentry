import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {parseAsString, useQueryState} from 'nuqs';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {QUERY_API_CLIENT} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getCsrfToken} from 'sentry/utils/getCsrfToken';
import {uniqueId} from 'sentry/utils/guid';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import type {Block, SeerExplorerRunId, ToolResult} from 'sentry/views/seerExplorer/types';

import type {useSeerExplorer} from './useSeerExplorer';

// Prototype: Seer chat on the harness v2 `chat` agent, shaped like `useSeerExplorer`.

const AGENT = 'chat';
const POLL_INTERVAL = 1000;
// Prototype: keep watching an idle conversation for other participants' messages.
const IDLE_POLL_INTERVAL = 3000;
// The agent answers by calling its output tool with `{answer: string}`.
const OUTPUT_TOOL = 'final_result';
// Seer accepts these image types, up to 5,000,000 bytes each.
export const HARNESS_IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
const MAX_IMAGE_BYTES = 5_000_000;

interface FilePart {
  blobId: string;
  contentType: string;
  type: 'file';
}

type ContentPart =
  | {text: string; type: 'text'}
  | FilePart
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
  images: PendingImage[];
  query: string;
  sentAt: string;
}

interface SendResponse {
  conversation?: {id: string};
}

interface UploadedBlob {
  contentType: string;
  id: string;
  size: number;
}

interface PendingImage {
  file: File;
  previewUrl: string;
}

export interface HarnessAttachments {
  add: (files: File[]) => void;
  images: PendingImage[];
  remove: (index: number) => void;
}

function blobPath(orgSlug: string, conversationId: string, blobId?: string) {
  const path = getApiUrl(
    '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/blobs/',
    {path: {organizationIdOrSlug: orgSlug, agent: AGENT, conversationId}}
  );
  return blobId ? `${path}${blobId}/` : path;
}

/**
 * Prototype: raw-body requests to Sentry's API. The API client JSON-encodes request bodies and
 * parses responses, so neither an upload nor an image download can go through it.
 */
export async function fetchSentryApi(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  if (init.method && init.method !== 'GET') {
    headers.set('X-CSRFToken', getCsrfToken());
  }
  const response = await fetch(`${QUERY_API_CLIENT.baseUrl}${path}`, {
    ...init,
    headers,
    credentials: 'include',
  });
  if (!response.ok) {
    const detail = await response
      .json()
      .then(body => (typeof body?.detail === 'string' ? body.detail : null))
      .catch(() => null);
    throw new Error(detail ?? t('Request failed with status %s', response.status));
  }
  return response;
}

async function uploadImage(orgSlug: string, conversationId: string, file: File) {
  const response = await fetchSentryApi(blobPath(orgSlug, conversationId), {
    method: 'POST',
    headers: {'Content-Type': file.type},
    body: file,
  });
  return (await response.json()) as UploadedBlob;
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

function toBlocks(
  messages: HarnessMessage[],
  imageSrc: (part: FilePart) => string
): Block[] {
  const blocks: Block[] = [];
  const blockByToolCall = new Map<string, Block>();

  for (const message of messages) {
    if (message.role === 'user') {
      blocks.push({
        id: message.id,
        timestamp: message.dateCreated,
        message: {role: 'user', content: textOf(message.content)},
        images: message.content
          .filter(part => part.type === 'file')
          .map(part => imageSrc(part)),
        author_user_id: message.actor?.actorId ?? undefined,
        queued: message.status === 'queued',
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

export function useSeerHarnessV2Chat(): ReturnType<typeof useSeerExplorer> & {
  attachments: HarnessAttachments;
} {
  const queryClient = useQueryClient();
  const organization = useOrganization({allowNull: true});
  const orgSlug = organization?.slug ?? '';
  const user = useUser();

  // Share Explorer's run id, so deep links and session switching reach the conversation.
  const {runId} = useSeerExplorerChatState();
  const dispatch = useSeerExplorerChatDispatch();
  const conversationId = runId === null ? null : String(runId);
  // Prototype: keep the chat link in the address bar, since copying it needs HTTPS.
  const [, setUrlRunId] = useQueryState('explorerRunId', parseAsString);
  const setConversationId = useCallback(
    (id: string | null) => {
      dispatch({type: 'set run id', payload: id});
      setUrlRunId(id);
    },
    [dispatch, setUrlRunId]
  );
  const [pending, setPending] = useState<PendingMessage[]>([]);
  // A ref, so a second send in the same tick sees the first create.
  const isCreating = useRef(false);
  const [hasSentInterrupt, setHasSentInterrupt] = useState(false);
  const [images, setImages] = useState<PendingImage[]>([]);

  // Object URLs hold their file in memory until revoked.
  const previewUrls = useRef(new Set<string>());
  useEffect(() => {
    const urls = previewUrls.current;
    return () => urls.forEach(url => URL.revokeObjectURL(url));
  }, []);

  const addImages = useCallback((files: File[]) => {
    const accepted = files.filter(file => {
      if (!HARNESS_IMAGE_TYPES.includes(file.type)) {
        toast.error(t('%s is not a PNG, JPEG, GIF or WebP image.', file.name));
        return false;
      }
      if (file.size > MAX_IMAGE_BYTES) {
        toast.error(t('%s is larger than 5 MB.', file.name));
        return false;
      }
      return true;
    });
    const added = accepted.map(file => {
      const previewUrl = URL.createObjectURL(file);
      previewUrls.current.add(previewUrl);
      return {file, previewUrl};
    });
    setImages(current => [...current, ...added]);
  }, []);

  const removeImage = useCallback((index: number) => {
    setImages(current => {
      const removed = current[index];
      if (removed) {
        URL.revokeObjectURL(removed.previewUrl);
        previewUrls.current.delete(removed.previewUrl);
      }
      return current.filter((_, i) => i !== index);
    });
  }, []);

  const {
    data,
    isError,
    error: pollError,
  } = useQuery({
    ...messagesApiOptions(orgSlug, conversationId ?? ''),
    retry: false,
    enabled:
      !!conversationId &&
      !!orgSlug &&
      !!organization?.features.includes('use-harness-v2-for-ask-seer'),
    refetchInterval: query => {
      const page = query.state.data?.json;
      if (query.state.status === 'error' || !page) {
        return query.state.status === 'error' ? false : POLL_INTERVAL;
      }
      return finishedRun(page) ? IDLE_POLL_INTERVAL : POLL_INTERVAL;
    },
  });

  const {mutate} = useMutation<SendResponse, RequestError | Error, PendingMessage>({
    mutationFn: async ({query, images: sentImages, conversationId: targetId}) => {
      const text = query ? [{type: 'text', text: query}] : [];

      const sendTo = async (id: string, content: Array<Record<string, unknown>>) => {
        const blobs = await Promise.all(
          sentImages.map(image => uploadImage(orgSlug, id, image.file))
        );
        return fetchMutation<SendResponse>({
          url: getApiUrl(
            '/organizations/$organizationIdOrSlug/agents/$agent/conversations/$conversationId/messages/',
            {path: {organizationIdOrSlug: orgSlug, agent: AGENT, conversationId: id}}
          ),
          method: 'POST',
          options: {headers: {'Idempotency-Key': uniqueId()}},
          data: {
            content: [
              ...content,
              ...blobs.map(blob => ({
                type: 'file',
                blobId: blob.id,
                contentType: blob.contentType,
              })),
            ],
          },
        });
      };

      if (targetId) {
        return sendTo(targetId, text);
      }
      // Blobs belong to a conversation, so images can only follow the message that creates it.
      const title = query || t('Image');
      const created = await fetchMutation<SendResponse>({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/agents/$agent/conversations/',
          {path: {organizationIdOrSlug: orgSlug, agent: AGENT}}
        ),
        method: 'POST',
        options: {headers: {'Idempotency-Key': uniqueId()}},
        data: {
          title: title.slice(0, 255),
          message: {
            content: text.length
              ? text
              : [{type: 'text', text: t('Look at this image.')}],
          },
        },
      });
      if (sentImages.length && created.conversation) {
        await sendTo(created.conversation.id, []);
      }
      return created;
    },
    onSuccess: (response, {conversationId: targetId}) => {
      if (response.conversation) {
        setConversationId(response.conversation.id);
      } else if (targetId) {
        queryClient.invalidateQueries({
          queryKey: messagesApiOptions(orgSlug, targetId).queryKey,
        });
      }
    },
    onError: error => {
      const detail =
        error instanceof RequestError ? error.responseJSON?.detail : error.message;
      toast.error(typeof detail === 'string' ? detail : t('Seer failed to respond.'));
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
    const imageSrc = (part: FilePart) =>
      blobPath(orgSlug, conversationId ?? '', part.blobId);
    const blocks = toBlocks(messages, imageSrc);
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
    blocks.push(...toBlocks(queued, imageSrc));
    blocks.push(
      ...visiblePending.map(message => ({
        id: `pending-user-${message.id}`,
        timestamp: message.sentAt,
        message: {role: 'user' as const, content: message.query},
        images: message.images.map(image => image.previewUrl),
        author_user_id: Number(user.id),
        queued: !!conversationId,
      }))
    );
    return {
      status: isProcessing ? ('processing' as const) : ('completed' as const),
      updated_at: lastActivity,
      blocks,
    };
  }, [
    conversationId,
    orgSlug,
    visiblePending,
    messages,
    queued,
    isProcessing,
    finished,
    user.id,
  ]);

  // TODO: Explorer's retry options (`_retry`) are ignored.
  const sendMessage = useCallback(
    (query: string, _retry?: unknown, explicitRunId?: SeerExplorerRunId | null) => {
      if (!orgSlug) {
        return;
      }
      // An explicit null run id asks for a new chat, so don't post into the open one.
      const targetId = explicitRunId === null ? null : conversationId;
      if (targetId === null) {
        // Until the new conversation's id is known, another send would create a second one.
        if (isCreating.current) {
          return;
        }
        isCreating.current = true;
        if (conversationId !== null) {
          setConversationId(null);
        }
      }
      const message: PendingMessage = {
        id: uniqueId(),
        conversationId: targetId,
        images,
        query,
        sentAt: new Date().toISOString(),
      };
      setPending(current => [...current, message]);
      setHasSentInterrupt(false);
      mutate(message);
      setImages([]);
    },
    [mutate, orgSlug, images, conversationId, setConversationId]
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
    // Explorer reads these from its run state; they are never sent. Harness v2 leaves billing
    // to the agent definition in Seer, so the composer's credit check is only an estimate.
    featureId: null,
    billingFeature: null,
    // Harness v2 conversations are shared: any member can post to one.
    ownerOnly: false,
    isPolling: isProcessing,
    isError,
    // A conversation that can't be fetched comes through `isError`; a failed run shows as a block.
    hasSessionLoadError: false,
    errorStatusCode: pollError instanceof RequestError ? pollError.status : undefined,
    // TODO: Detect a run that stops making progress.
    isTimedOut: false,
    sendMessage,
    // TODO: Keep a failed send's query so it can be retried; for now it only shows a toast.
    requestError: null,
    runId: conversationId,
    switchToRun,
    startNewSession,
    interruptRun,
    hasSentInterrupt,
    // TODO: Harness v2 has no user-input requests or model selection yet.
    respondToUserInput: () => {},
    chatModelSelection: null,
    attachments: {images, add: addImages, remove: removeImage},
  };
}
