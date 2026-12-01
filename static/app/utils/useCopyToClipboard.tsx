import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';

type CopyCallback = (
  text: string,
  /**
   * Optional options to customize the copy operation.
   * @default {successMessage: t('Copied to clipboard'), errorMessage: t('Error copying to clipboard')}
   * Pass `null` to disable any toast messages.
   */
  options?: {errorMessage?: React.ReactNode; successMessage?: React.ReactNode} | null
) => Promise<string | void>;

/**
 * The legacy copy command writes through a copy event, so no temporary text field is
 * needed to hold a selection. Some browsers still allow it when the async clipboard API is
 * missing (insecure contexts, older browsers) or blocked by a permission policy.
 */
function legacyCopy(text: string): boolean {
  let copied = false;
  const handleCopy = (event: ClipboardEvent) => {
    if (!event.clipboardData) {
      return;
    }
    event.clipboardData.setData('text/plain', text);
    event.preventDefault();
    // Components that intercept their own copy events must not replace this text.
    event.stopImmediatePropagation();
    copied = true;
  };

  document.addEventListener('copy', handleCopy, {capture: true});
  try {
    return document.execCommand('copy') && copied;
  } catch {
    return false;
  } finally {
    document.removeEventListener('copy', handleCopy, {capture: true});
  }
}

/**
 * Resolves to the copied text, or to undefined when the browser refused every way to
 * write the clipboard.
 */
export async function copyToClipboard(
  text: string,
  /**
   * Optional options to customize the copy operation.
   * @default {successMessage: t('Copied to clipboard'), errorMessage: t('Error copying to clipboard')}
   * Pass `null` to disable any toast messages.
   */
  options?: {errorMessage?: React.ReactNode; successMessage?: React.ReactNode} | null
): Promise<string | undefined> {
  const successMessage =
    options === null ? undefined : (options?.successMessage ?? t('Copied to clipboard'));
  const errorMessage =
    options === null
      ? undefined
      : (options?.errorMessage ?? t('Error copying to clipboard'));

  let copied: boolean;
  try {
    await navigator.clipboard.writeText(text);
    copied = true;
  } catch {
    copied = legacyCopy(text);
  }

  if (!copied) {
    if (errorMessage) {
      toast.error(errorMessage);
    }
    return undefined;
  }

  if (successMessage) {
    toast.success(successMessage);
  }
  return text;
}

export function useCopyToClipboard(): {copy: CopyCallback} {
  return {
    copy: copyToClipboard,
  };
}
