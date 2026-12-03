import {skipToken, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {SeerExplorerRunId} from './types';

const ALL_EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'] as const;

export type ReasoningEffort = (typeof ALL_EFFORTS)[number];

/** The model and reasoning effort a chat message runs on, as the chat endpoint takes it. */
export interface ChatModelSelection {
  model: string;
  reasoning_effort: ReasoningEffort;
}

interface ChatModel {
  /** The alias Seer maps to a model. */
  alias: string;
  defaultEffort: ReasoningEffort;
  efforts: readonly ReasoningEffort[];
  label: string;
}

/**
 * The models Seer chat offers. The backend validates picks against the same aliases and
 * efforts (src/sentry/seer/agent/model_selection.py), and Seer rejects aliases it
 * doesn't know, so a model goes here only after both accept it.
 */
export const CHAT_MODELS: readonly ChatModel[] = [
  {alias: 'opus-5.5', label: 'Opus 5.5', efforts: ALL_EFFORTS, defaultEffort: 'medium'},
  {
    alias: 'sonnet-5.5',
    label: 'Sonnet 5.5',
    efforts: ALL_EFFORTS,
    defaultEffort: 'medium',
  },
  {alias: 'haiku-5.5', label: 'Haiku 5.5', efforts: ALL_EFFORTS, defaultEffort: 'medium'},
];

/**
 * What chats and Slack conversations run on until the organization sets its own default.
 * The backend falls back to the same selection.
 */
export const DEFAULT_CHAT_MODEL_SELECTION: ChatModelSelection = {
  model: 'sonnet-5.5',
  reasoning_effort: 'medium',
};

export function getChatModel(alias: string): ChatModel | undefined {
  return CHAT_MODELS.find(model => model.alias === alias);
}

export function getReasoningEffortLabel(effort: ReasoningEffort): string {
  switch (effort) {
    case 'low':
      return t('Low');
    case 'medium':
      return t('Medium');
    case 'high':
      return t('High');
    case 'xhigh':
      return t('Extra high');
    case 'max':
      return t('Max');
    default:
      return effort;
  }
}

interface ChatModelPicks {
  /** What chats start on when the user has no last pick. */
  default_model_selection: ChatModelSelection;
  /** The model and effort the user last picked by hand, which their new chats start on. */
  last_model_selection: ChatModelSelection | null;
}

const PICK_MUTATION_KEY = ['seer-chat-model-pick'];

const CHAT_MODEL_SELECTION_URL =
  '/organizations/$organizationIdOrSlug/seer/chat-model-selection/';

function chatModelPicksApiOptions(orgSlug: string | null) {
  return apiOptions.as<ChatModelPicks>()(CHAT_MODEL_SELECTION_URL, {
    path: orgSlug ? {organizationIdOrSlug: orgSlug} : skipToken,
    // A pick updates this cache as we store it, and saving the organization's default in
    // this tab invalidates it. A pick in another tab, or an admin changing the default
    // elsewhere, makes it stale.
    staleTime: 60_000,
  });
}

/** Matches the query for the user's last pick and the organization's default. */
export function chatModelSelectionQueryFilter(orgSlug: string) {
  return apiOptions.queryFilter(CHAT_MODEL_SELECTION_URL, {
    path: {organizationIdOrSlug: orgSlug},
  });
}

interface ChatModelSelectionState {
  /** The organization's default, which the picker offers as its own entry. Undefined until it loads. */
  defaultSelection: ChatModelSelection | undefined;
  /** Whether the picker shows its default entry as chosen. */
  followsDefault: boolean;
  /**
   * Whether the chat has started, which locks its model. Changing the model or effort
   * mid-chat would bill most of the cached conversation again.
   */
  readOnly: boolean;
  /** What the picker shows. Undefined for a new chat until the user's picks load. */
  selection: ChatModelSelection | undefined;
  /** What the next message sends: a new chat's pick. A started chat keeps its model. */
  sentSelection: ChatModelSelection | undefined;
  /**
   * Stores a hand pick as the user's last pick, which new chats start on. Null picks the
   * default and clears the last pick.
   */
  setSelection: (selection: ChatModelSelection | null) => void;
}

/**
 * The model and effort of the chat on screen, for organizations on token billing. A new
 * chat shows the user's last pick, else the organization's default, and takes a pick until
 * its first message goes out. A started chat shows its own model read-only. Null for other
 * organizations, which keep Seer's default model, for runs that aren't chats, which keep
 * their feature's model, for chats Seer stored no model for, and while the open run loads.
 */
export function useChatModelSelection({
  runId,
  runIsChat,
  runSelection,
  isSending,
}: {
  /** Whether a new chat's first message is on its way, which locks its model. */
  isSending: boolean;
  runId: SeerExplorerRunId | null;
  /** Whether the open run is a chat. Undefined until it loads. */
  runIsChat: boolean | undefined;
  /** The open chat's model and effort. Undefined until we know them. */
  runSelection: ChatModelSelection | null | undefined;
}): ChatModelSelectionState | null {
  const organization = useOrganization({allowNull: true});
  const queryClient = useQueryClient();
  const canPickModel = !!organization && isTokenBilledSeerEnabled(organization);
  const options = chatModelPicksApiOptions(canPickModel ? organization.slug : null);
  const {data} = useQuery(options);
  // An earlier pick's response would overwrite a later pick, which a new chat's first
  // message may be about to send.
  const isLatestPick = () =>
    queryClient.isMutating({mutationKey: PICK_MUTATION_KEY}) === 1;
  const {mutate: storePick} = useMutation({
    mutationKey: PICK_MUTATION_KEY,
    // One at a time, so the last pick is the one stored.
    scope: {id: 'seer-chat-model-pick'},
    mutationFn: (params: {orgSlug: string; selection: ChatModelSelection | null}) =>
      fetchMutation<ChatModelPicks>({
        method: 'PUT',
        url: getApiUrl(CHAT_MODEL_SELECTION_URL, {
          path: {organizationIdOrSlug: params.orgSlug},
        }),
        data: {model_selection: params.selection},
      }),
    onMutate: async ({selection}) => {
      // A refetch that lands after the pick would undo it.
      await queryClient.cancelQueries({queryKey: options.queryKey});
      queryClient.setQueryData(options.queryKey, previous =>
        previous
          ? {...previous, json: {...previous.json, last_model_selection: selection}}
          : previous
      );
    },
    onSuccess: picks => {
      if (isLatestPick()) {
        queryClient.setQueryData(options.queryKey, previous => ({
          json: picks,
          headers: previous?.headers ?? {},
        }));
      }
    },
    onError: () => {
      toast.error(t('Failed to save your model pick'));
      if (isLatestPick()) {
        queryClient.invalidateQueries({queryKey: options.queryKey});
      }
    },
  });

  if (
    !canPickModel ||
    (runId !== null && (runIsChat !== true || runSelection === null))
  ) {
    return null;
  }
  const selection =
    runId === null
      ? data && (data.last_model_selection ?? data.default_model_selection)
      : (runSelection ?? undefined);
  return {
    selection,
    sentSelection: runId === null ? selection : undefined,
    defaultSelection: data?.default_model_selection,
    followsDefault: runId === null && data?.last_model_selection === null,
    readOnly: runId !== null || isSending,
    setSelection: picked => storePick({orgSlug: organization.slug, selection: picked}),
  };
}
