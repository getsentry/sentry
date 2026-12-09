import {useCallback, useSyncExternalStore} from 'react';

import {useDateTimeFormatter} from '@sentry/scraps/dateTime';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {toast} from '@sentry/scraps/toast';

import {useExplorerAutofix} from 'sentry/components/events/autofix/useExplorerAutofix';
import {NODE_ENV} from 'sentry/constants';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useOrganization} from 'sentry/utils/useOrganization';

type IssueAndEventToMarkdown =
  typeof import('./issueAndEventToMarkdown').issueAndEventToMarkdown;

let loadedFormatter: IssueAndEventToMarkdown | undefined;

/**
 * The markdown formatters are only needed once something is copied, so they
 * stay out of the page's initial code.
 */
export function loadIssueAndEventToMarkdown(): Promise<IssueAndEventToMarkdown> {
  return import('./issueAndEventToMarkdown').then(module => {
    loadedFormatter = module.issueAndEventToMarkdown;
    return module.issueAndEventToMarkdown;
  });
}

/**
 * Runs `callback` with the markdown formatter. Once the formatter has loaded
 * the callback runs synchronously, which keeps a clipboard write inside the
 * click or key press that asked for it. Browsers that require a user gesture
 * for clipboard access can otherwise reject the write.
 */
export function withIssueAndEventToMarkdown(
  callback: (formatter: IssueAndEventToMarkdown) => void
) {
  if (loadedFormatter) {
    callback(loadedFormatter);
    return;
  }
  loadIssueAndEventToMarkdown().then(callback, () => {
    toast.error(t('Error copying to clipboard'));
  });
}

// Simple store for active thread ID from the UI with subscription support
let _activeThreadId: number | undefined;
const _listeners = new Set<() => void>();

export function setActiveThreadId(threadId: number | undefined) {
  _activeThreadId = threadId;
  _listeners.forEach(listener => listener());
}

function getActiveThreadId() {
  return _activeThreadId;
}

export function useActiveThreadId() {
  return useSyncExternalStore(callback => {
    _listeners.add(callback);
    return () => _listeners.delete(callback);
  }, getActiveThreadId);
}

export const useCopyIssueDetails = (group: Group, event?: Event) => {
  const organization = useOrganization();
  const formatDateTime = useDateTimeFormatter();

  const {runState: autofixData, autofixFormatted} = useExplorerAutofix(group, {
    enabled: false,
  });
  const activeThreadId = useActiveThreadId();

  const {copy} = useCopyToClipboard();

  const handleCopyIssueDetailsAsMarkdown = useCallback(() => {
    withIssueAndEventToMarkdown(issueAndEventToMarkdown => {
      const text = issueAndEventToMarkdown({
        group,
        event,
        autofixData,
        activeThreadId,
        organization,
        autofixFormatted,
        formatDateTime,
      });
      copy(text, {successMessage: t('Copied issue to clipboard as Markdown')}).then(
        () => {
          trackAnalytics('issue_details.copy_issue_details_as_markdown', {
            organization,
            groupId: group.id,
            eventId: event?.id,
            hasAutofix: Boolean(autofixData),
          });
        }
      );
    });
  }, [
    copy,
    group,
    event,
    autofixData,
    activeThreadId,
    organization,
    autofixFormatted,
    formatDateTime,
  ]);

  useHotkeys([
    {
      hotkey: 'Mod+Alt+C',
      callback: handleCopyIssueDetailsAsMarkdown,
      options: {preventDefault: NODE_ENV !== 'development'},
    },
  ]);
};
