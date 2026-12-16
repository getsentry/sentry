import {useEffect, useRef} from 'react';
import {parseAsString, useQueryState} from 'nuqs';

import {isSeerExplorerEnabled} from 'sentry/utils/seer/isSeerExplorerEnabled';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * Query param that opens Seer on a new chat with its value in the composer, e.g.
 * `/orgredirect/organizations/:orgslug/issues/?explorerPrompt=Why%20is%20checkout%20slow`.
 * The prompt is never sent for the user: anyone can write such a link.
 */
const PROMPT_QUERY_PARAM = 'explorerPrompt';

export const MAX_PROMPT_PARAM_LENGTH = 2000;

// Control characters other than newline and tab.
const CONTROL_CHARACTERS = /[^\P{Cc}\n\t]/gu;
// Format characters (zero-width, bidi overrides, Unicode tags) and variation selectors
// other than U+FE0F can hide text or reorder what the user reads before sending.
const HIDDEN_CHARACTERS = /[\p{Cf}\u{FE00}-\u{FE0E}\u{E0100}-\u{E01EF}]/gu;

/**
 * Returns the prompt from a link's query param as plain text, or null when the link
 * has no usable prompt. A prompt that is too long is rejected rather than cut, since
 * cutting it could change what it asks.
 */
export function sanitizePromptParam(value: string | null): string | null {
  if (!value) {
    return null;
  }
  const prompt = value
    .normalize('NFC')
    .replace(/\r\n?/g, '\n')
    .replace(CONTROL_CHARACTERS, '')
    .replace(HIDDEN_CHARACTERS, '')
    // Runs of blank lines could push part of the prompt out of view.
    .replace(/\n{3,}/g, '\n\n')
    .trim();
  if (!prompt || prompt.length > MAX_PROMPT_PARAM_LENGTH) {
    return null;
  }
  return prompt;
}

/**
 * Hands the prompt from the `explorerPrompt` param to `onPrompt` once, then removes the
 * param, so a reload or a copied URL doesn't fill the composer again. Orgs without Seer
 * Explorer only lose the param.
 */
export function useSeerExplorerPromptDeepLink({
  onPrompt,
}: {
  onPrompt: (prompt: string) => void;
}) {
  const [value, setValue] = useQueryState(
    PROMPT_QUERY_PARAM,
    parseAsString.withOptions({history: 'replace'})
  );
  const organization = useOrganization({allowNull: true});
  const hasHandledRef = useRef(false);

  useEffect(() => {
    if (value === null) {
      hasHandledRef.current = false;
      return;
    }
    if (!organization || hasHandledRef.current) {
      return;
    }
    hasHandledRef.current = true;
    setValue(null);

    const prompt = sanitizePromptParam(value);
    if (prompt !== null && isSeerExplorerEnabled(organization)) {
      onPrompt(prompt);
    }
  }, [value, setValue, organization, onPrompt]);
}
