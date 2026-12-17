import {useEffect} from 'react';
import {parseAsString, useQueryStates} from 'nuqs';

import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

// Small enough to fit in the composer without scrolling, since a user can only review
// what they can see before sending it.
export const MAX_PROMPT_PARAM_LENGTH = 280;
const MAX_PROMPT_PARAM_LINES = 3;

// Control characters other than newline and tab.
const CONTROL_CHARACTERS = /[^\P{Cc}\n\t]/gu;
// Characters that hide text or reorder what the user reads: format characters
// (zero-width, bidi overrides, Unicode tags), variation selectors other than U+FE0F,
// and fillers that render blank.
const HIDDEN_CHARACTERS =
  /[\p{Cf}\u{FE00}-\u{FE0E}\u{E0100}-\u{E01EF}\u{034F}\u{115F}\u{1160}\u{2800}\u{3164}\u{FFA0}]/gu;

/**
 * Returns the prompt from a link's query param as plain text, or null when the link
 * has no usable prompt. A prompt that is too long or starts a slash command is
 * rejected rather than changed, since changing it could change what it asks.
 */
export function sanitizePromptParam(value: string | null): string | null {
  if (!value) {
    return null;
  }
  const prompt = value
    .replace(/\r\n?|[\u2028\u2029]/g, '\n')
    .replace(CONTROL_CHARACTERS, '')
    .replace(HIDDEN_CHARACTERS, '')
    // Runs of spaces could wrap part of the prompt out of view.
    .replace(/[^\S\n]+/g, ' ')
    .trim()
    .normalize('NFC');
  if (
    !prompt ||
    prompt.startsWith('/') ||
    prompt.length > MAX_PROMPT_PARAM_LENGTH ||
    prompt.split('\n').length > MAX_PROMPT_PARAM_LINES
  ) {
    return null;
  }
  return prompt;
}

/**
 * Opens Seer from a link such as
 * `/orgredirect/organizations/:orgslug/issues/?explorerPrompt=Why%20is%20checkout%20slow`.
 * Anyone can write such a link, so the prompt only fills the composer and is never sent
 * for the user.
 *
 * Hands the prompt from the `explorerPrompt` param to `onPrompt`, then removes the param,
 * so a reload or a copied URL doesn't fill the composer again. It also removes
 * `explorerRunId`, which would otherwise point at a chat that isn't showing. Orgs without
 * Seer Explorer only lose the params.
 */
export function useSeerExplorerPromptDeepLink({
  onPrompt,
}: {
  onPrompt: (prompt: string) => void;
}) {
  const organization = useOrganization({allowNull: true});
  const [{explorerPrompt}, setParams] = useQueryStates(
    {explorerPrompt: parseAsString, explorerRunId: parseAsString},
    {history: 'replace'}
  );

  useEffect(() => {
    if (explorerPrompt === null) {
      return;
    }
    setParams({explorerPrompt: null, explorerRunId: null});

    const prompt = sanitizePromptParam(explorerPrompt);
    if (prompt !== null && isSeerExplorerEnabled(organization)) {
      onPrompt(prompt);
    }
  }, [explorerPrompt, setParams, organization, onPrompt]);
}
