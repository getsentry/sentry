import {useState} from 'react';
import {useQuery} from '@tanstack/react-query';

import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';

export type ReasoningEffort = 'low' | 'medium' | 'high' | 'xhigh' | 'max';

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

const ALL_EFFORTS: readonly ReasoningEffort[] = ['low', 'medium', 'high', 'xhigh', 'max'];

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

const chatModelSelectionApiOptions = (orgSlug: string) =>
  apiOptions.as<{model_selection: ChatModelSelection}>()(
    '/organizations/$organizationIdOrSlug/seer/chat-model-selection/',
    // The server's value only changes when this tab sends a message, and the pick made
    // here takes over from then on.
    {path: {organizationIdOrSlug: orgSlug}, staleTime: Infinity}
  );

interface ChatModelSelectionState {
  /** Undefined until the user's last pick loads. */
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
  const canPickModel = !!organization?.features.includes('token-billed-seer-enabled');
  const {data} = useQuery({
    ...chatModelSelectionApiOptions(organization?.slug ?? ''),
    enabled: canPickModel && !!organization,
  });
  const [picked, setPicked] = useState<ChatModelSelection | null>(null);

  if (!canPickModel) {
    return null;
  }
  // Until the last pick loads, messages go without one and the server applies it.
  return {selection: picked ?? data?.model_selection, setSelection: setPicked};
}
