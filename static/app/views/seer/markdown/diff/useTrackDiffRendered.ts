import {useContext, useEffect} from 'react';
import {SEARCH_GEN_AI__CONVERSATION__ID} from '@sentry/conventions/attributes/search';
import * as Sentry from '@sentry/react';

import {SeerEmbedScopeContext} from 'sentry/views/seer/markdown/embeds/renderTracking';

/** How a diff code block ended up on screen, from best to worst. */
type DiffRendering = 'line_numbers' | 'no_line_numbers' | 'code_block';

/** Diffs already reported this page load, since a message can remount. */
const reportedDiffs = new Set<string>();

/**
 * Logs how a diff code block was rendered, to see how often models write diffs
 * that we can't show with line numbers or at all.
 */
export function useTrackDiffRendered(diff: string, rendering: DiffRendering): void {
  const scope = useContext(SeerEmbedScopeContext);

  useEffect(() => {
    if (!scope) {
      return;
    }

    const messageKey = `${scope.conversationId}:${scope.messageId}`;
    const diffKey = `${messageKey}:${diff}`;
    if (reportedDiffs.has(diffKey)) {
      return;
    }
    reportedDiffs.add(diffKey);

    // The diff itself stays out of the log because it's the user's code.
    Sentry.logger.info('Seer diff rendered', {
      'seer_diff.rendering': rendering,
      'seer_diff.surface': scope.surface,
      'seer_diff.message_key': messageKey,
      [SEARCH_GEN_AI__CONVERSATION__ID]: scope.conversationId,
    });
  }, [diff, rendering, scope]);
}
