import {
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';

import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {canPickSeerChatModel} from 'sentry/utils/seer/canPickSeerChatModel';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {SeerExplorerRunId} from './types';

export type ReasoningEffort = 'low' | 'medium' | 'high' | 'xhigh' | 'max';

/** The model and reasoning effort a chat message runs on, as the chat endpoint takes it. */
export interface SeerModelSelection {
  model: string;
  reasoning_effort: ReasoningEffort;
}

export interface SeerModel {
  /** The alias Seer maps to a model. */
  alias: string;
  /** The effort a pick of this model starts on. */
  default_effort: ReasoningEffort;
  efforts: ReasoningEffort[];
  label: string;
}

/** The models Seer chat offers, from the seer.chat.models option. */
export interface SeerModels {
  /** The selection seer.chat.default-selection names. Null when chat offers no models. */
  default_selection: SeerModelSelection | null;
  models: SeerModel[];
}

const SEER_MODELS_URL = '/organizations/$organizationIdOrSlug/seer/chat-models/';

function seerModelsApiOptions(orgSlug: string | null) {
  return apiOptions.as<SeerModels>()(SEER_MODELS_URL, {
    path: orgSlug ? {organizationIdOrSlug: orgSlug} : skipToken,
    // The list changes only when the option does. A pick or a chat message on a model the
    // list dropped fails, and a failed message refetches the list.
    staleTime: 5 * 60_000,
  });
}

/**
 * The models Seer chat offers, for organizations that pick the chat model. Undefined until
 * they load, and for other organizations.
 */
export function useSeerModels(organization: Organization | null): SeerModels | undefined {
  const canPickModel = !!organization && canPickSeerChatModel(organization);
  const {data} = useQuery(seerModelsApiOptions(canPickModel ? organization.slug : null));
  return data;
}

export function getSeerModel(
  models: readonly SeerModel[],
  alias: string
): SeerModel | undefined {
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

/** A selection as its model's label and its effort, e.g. "Opus 5.5 · Medium". */
export function getSeerModelSelectionLabel(
  models: readonly SeerModel[],
  selection: SeerModelSelection
): string {
  const modelLabel = getSeerModel(models, selection.model)?.label ?? selection.model;
  return `${modelLabel} · ${getReasoningEffortLabel(selection.reasoning_effort)}`;
}

interface ChatModelPicks {
  /** What chats start on when the user has no last pick. Null when chat offers no models. */
  default_model_selection: SeerModelSelection | null;
  /** The model and effort the user last picked by hand, which their new chats start on. */
  last_model_selection: SeerModelSelection | null;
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

/**
 * Refetches the models and the user's picks after the server rejected a model or effort we
 * cached, so the next message starts on one chat still offers.
 */
export function invalidateSeerModelQueries(queryClient: QueryClient, orgSlug: string) {
  const path = {organizationIdOrSlug: orgSlug};
  void queryClient.invalidateQueries(apiOptions.queryFilter(SEER_MODELS_URL, {path}));
  void queryClient.invalidateQueries(
    apiOptions.queryFilter(CHAT_MODEL_SELECTION_URL, {path})
  );
}

interface ChatModelSelectionState {
  /** The organization's default, which the picker offers as its own entry. Undefined until it loads. */
  defaultSelection: SeerModelSelection | undefined;
  /** Whether the picker shows its default entry as chosen. */
  followsDefault: boolean;
  /** The models the picker offers. Empty until they load. */
  models: readonly SeerModel[];
  /**
   * Whether the chat has started, which locks its model. Changing the model or effort
   * mid-chat would bill most of the cached conversation again.
   */
  readOnly: boolean;
  /**
   * What the picker shows. Undefined until the models load, and for a new chat until the
   * user's picks load.
   */
  selection: SeerModelSelection | undefined;
  /**
   * What the next message sends: a new chat's pick, or the model that replaced a started
   * chat's retired one. Seer runs the chat on its retired model until a message carries it.
   */
  sentSelection: SeerModelSelection | undefined;
  /**
   * Stores a hand pick as the user's last pick, which new chats start on. Null picks the
   * default and clears the last pick.
   */
  setSelection: (selection: SeerModelSelection | null) => void;
}

/**
 * The model and effort of the chat on screen, for organizations on token billing. A new
 * chat shows the user's last pick, else the organization's default, and takes a pick until
 * its first message goes out. A started chat shows its own model read-only. Without the
 * rollout flag, the picker hides and new chats keep Seer's default, but a started chat
 * still sends the model that replaced its retired one. Null for other organizations, which
 * keep Seer's default model, when chat offers no models, for runs that aren't chats, which
 * keep their feature's model, for chats Seer stored no model for, and while the open run
 * loads.
 */
export function useChatModelSelection({
  runId,
  runIsChat,
  runSelection,
  runSelectionReplaced,
  isSending,
}: {
  /** Whether a new chat's first message is on its way, which locks its model. */
  isSending: boolean;
  runId: SeerExplorerRunId | null;
  /** Whether the open run is a chat. Undefined until it loads. */
  runIsChat: boolean | undefined;
  /** The open chat's model and effort. Undefined until we know them. */
  runSelection: SeerModelSelection | null | undefined;
  /** Whether runSelection replaced the chat's retired model or effort. */
  runSelectionReplaced: boolean | undefined;
}): ChatModelSelectionState | null {
  const organization = useOrganization({allowNull: true});
  const queryClient = useQueryClient();
  const seerModels = useSeerModels(organization);
  const isTokenBilled = !!organization && isTokenBilledSeerEnabled(organization);
  const canPickModel = !!organization && canPickSeerChatModel(organization);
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
    mutationFn: (params: {orgSlug: string; selection: SeerModelSelection | null}) =>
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

  const isNewChat = runId === null;
  if (
    !isTokenBilled ||
    (isNewChat && !canPickModel) ||
    seerModels?.models.length === 0 ||
    (!isNewChat && (runIsChat !== true || runSelection === null))
  ) {
    return null;
  }
  const chatSelection = isNewChat
    ? (data?.last_model_selection ?? data?.default_model_selection ?? undefined)
    : (runSelection ?? undefined);
  return {
    // The picker needs the models' labels and efforts, which load only with the rollout flag.
    selection: seerModels ? chatSelection : undefined,
    sentSelection: isNewChat || runSelectionReplaced ? chatSelection : undefined,
    models: seerModels?.models ?? [],
    defaultSelection: data?.default_model_selection ?? undefined,
    followsDefault: isNewChat && data?.last_model_selection === null,
    readOnly: !isNewChat || isSending,
    setSelection: picked => storePick({orgSlug: organization.slug, selection: picked}),
  };
}
