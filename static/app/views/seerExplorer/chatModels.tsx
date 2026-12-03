import {skipToken, useQuery, useQueryClient} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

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

function chatModelSelectionApiOptions(orgSlug: string | null) {
  return apiOptions.as<{model_selection: ChatModelSelection}>()(
    '/organizations/$organizationIdOrSlug/seer/chat-model-selection/',
    // A pick goes into this cache, and the server stores it with the next message, so the
    // two only differ when another tab picks.
    {path: orgSlug ? {organizationIdOrSlug: orgSlug} : skipToken, staleTime: Infinity}
  );
}

interface ChatModelSelectionState {
  /**
   * Undefined until the user's last pick loads. Messages sent before then carry none, so
   * a new chat starts on the last pick and an open chat keeps its model.
   */
  selection: ChatModelSelection | undefined;
  setSelection: (selection: ChatModelSelection) => void;
}

/**
 * The model and effort the chat sends with each message, for organizations on token
 * billing. It starts on the user's last pick in the organization, else the default, and
 * a change applies from the next message. Null for other organizations, which keep
 * Seer's default model.
 */
export function useChatModelSelection(): ChatModelSelectionState | null {
  const organization = useOrganization({allowNull: true});
  const queryClient = useQueryClient();
  const canPickModel = !!organization && isTokenBilledSeerEnabled(organization);
  // Every chat in the page shares the pick, so it survives a chat remounting or popping out.
  const options = chatModelSelectionApiOptions(canPickModel ? organization.slug : null);
  const {data} = useQuery(options);

  if (!canPickModel) {
    return null;
  }
  return {
    selection: data?.model_selection,
    setSelection: selection =>
      queryClient.setQueryData(options.queryKey, previous => ({
        json: {model_selection: selection},
        headers: previous?.headers ?? {},
      })),
  };
}
