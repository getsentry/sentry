import {skipToken, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

import {
  useSeerExplorerChatDispatch,
  useSeerExplorerChatState,
} from './seerExplorerChatStateContext';
import type {SeerExplorerRunId} from './types';

export type ReasoningEffort = 'low' | 'medium' | 'high' | 'xhigh' | 'max';

/** The model and reasoning effort a chat message runs on, as the chat endpoint takes it. */
export interface ChatModelSelection {
  model: string;
  reasoning_effort: ReasoningEffort;
}

export interface ChatModel {
  /** The alias Seer maps to a model. */
  alias: string;
  /** The effort a pick of this model starts on. */
  default_effort: ReasoningEffort;
  efforts: ReasoningEffort[];
  label: string;
}

/** The models Seer chat offers, from the seer.chat.models option. */
export interface ChatModels {
  /** What chats run on until the organization sets its own default. */
  default_selection: ChatModelSelection;
  models: ChatModel[];
}

function chatModelsApiOptions(orgSlug: string | null) {
  return apiOptions.as<ChatModels>()(
    '/organizations/$organizationIdOrSlug/seer/chat-models/',
    {
      path: orgSlug ? {organizationIdOrSlug: orgSlug} : skipToken,
      // The list changes only when the option does, and a pick of a model the list
      // dropped fails with a message.
      staleTime: 5 * 60_000,
    }
  );
}

/**
 * The models Seer chat offers, for organizations on token billing. Undefined until they
 * load, and for other organizations.
 */
export function useChatModels(organization: Organization | null): ChatModels | undefined {
  const canPickModel = !!organization && isTokenBilledSeerEnabled(organization);
  const {data} = useQuery(chatModelsApiOptions(canPickModel ? organization.slug : null));
  return data;
}

export function getChatModel(
  models: readonly ChatModel[],
  alias: string
): ChatModel | undefined {
  return models.find(model => model.alias === alias);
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

/** A model the user picked by hand in one chat. */
export interface ChatModelChoice {
  /** Whether the user picked the default rather than a model, so their new chats follow it. */
  followsDefault: boolean;
  selection: ChatModelSelection;
}

interface ChatModelPicks {
  /** What chats start on when the user has no last pick. */
  default_model_selection: ChatModelSelection;
  /** The model and effort the user last picked by hand, which their new chats start on. */
  last_model_selection: ChatModelSelection | null;
}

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
  /** The models the picker offers. Empty until they load. */
  models: readonly ChatModel[];
  /**
   * The open chat's model and effort when they replaced the chat's retired ones. Seer runs
   * the chat on the retired model until a message carries these.
   */
  replacedSelection: ChatModelSelection | undefined;
  /** What the picker shows. Undefined until the models and the user's last pick load. */
  selection: ChatModelSelection | undefined;
  /**
   * Applies a hand pick to the chat from its next message and stores it as the user's
   * last pick. Null picks the default and clears the last pick.
   */
  setSelection: (selection: ChatModelSelection | null) => void;
}

/**
 * The model and effort of the chat on screen, for organizations on token billing. An
 * open chat shows its own, and a new chat the user's last pick, else the organization's
 * default. Null for other organizations, which keep Seer's default model, and for runs that
 * aren't chats, which keep their feature's model.
 */
export function useChatModelSelection({
  runId,
  runIsChat,
  runSelection,
  runSelectionReplaced,
}: {
  runId: SeerExplorerRunId | null;
  /** Whether the open run is a chat. Undefined until it loads. */
  runIsChat: boolean | undefined;
  /** The open chat's model and effort, from its run state. */
  runSelection: ChatModelSelection | null | undefined;
  /** Whether runSelection replaced the chat's retired model or effort. */
  runSelectionReplaced: boolean | undefined;
}): ChatModelSelectionState | null {
  const organization = useOrganization({allowNull: true});
  const queryClient = useQueryClient();
  const {modelChoice} = useSeerExplorerChatState();
  const dispatch = useSeerExplorerChatDispatch();
  const chatModels = useChatModels(organization);
  const canPickModel = !!organization && isTokenBilledSeerEnabled(organization);
  const options = chatModelPicksApiOptions(canPickModel ? organization.slug : null);
  const {data} = useQuery(options);
  const {mutate: storePick} = useMutation({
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
    onSuccess: picks =>
      queryClient.setQueryData(options.queryKey, previous => ({
        json: picks,
        headers: previous?.headers ?? {},
      })),
    onError: () => {
      // The chat still gets the pick from its next message. Only new chats miss it.
      toast.error(t('Failed to save your model pick for new chats'));
      queryClient.invalidateQueries({queryKey: options.queryKey});
    },
  });

  if (!canPickModel || (runId !== null && runIsChat === false)) {
    return null;
  }
  const openChatSelection = runId === null ? undefined : runSelection;
  const startingSelection =
    data && (data.last_model_selection ?? data.default_model_selection);
  return {
    selection: chatModels
      ? (modelChoice?.selection ?? openChatSelection ?? startingSelection)
      : undefined,
    models: chatModels?.models ?? [],
    replacedSelection:
      runSelectionReplaced && openChatSelection ? openChatSelection : undefined,
    defaultSelection: data?.default_model_selection,
    followsDefault: modelChoice
      ? modelChoice.followsDefault
      : runId === null && data?.last_model_selection === null,
    setSelection: selection => {
      const chosen = selection ?? data?.default_model_selection;
      if (!chosen) {
        return;
      }
      dispatch({
        type: 'set model choice',
        payload: {selection: chosen, followsDefault: selection === null},
      });
      queryClient.setQueryData(options.queryKey, previous =>
        previous
          ? {...previous, json: {...previous.json, last_model_selection: selection}}
          : previous
      );
      storePick({orgSlug: organization.slug, selection});
    },
  };
}
