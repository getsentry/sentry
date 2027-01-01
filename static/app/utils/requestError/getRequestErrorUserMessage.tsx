import {t} from 'sentry/locale';

import {RequestError} from './requestError';

const DEFAULT_FALLBACK = t('Something went wrong. Please try again.');

function getResponseDetail(responseJSON: unknown): unknown {
  const response = Array.isArray(responseJSON) ? responseJSON[0] : responseJSON;

  if (!response || typeof response !== 'object') {
    return undefined;
  }

  if ('detail' in response) {
    return response.detail;
  }

  if ('details' in response) {
    return response.details;
  }

  return undefined;
}

/**
 * User-facing copy for failed API requests. Prefer server `detail` when present,
 * otherwise map common HTTP statuses to friendly text.
 */
export function getRequestErrorUserMessage(
  err: unknown,
  fallback: string = DEFAULT_FALLBACK
): string {
  if (!(err instanceof RequestError)) {
    if (err instanceof Error && err.message) {
      return err.message;
    }
    return fallback;
  }

  const detail = getResponseDetail(err.responseJSON);
  if (typeof detail === 'string' && detail.trim()) {
    const errorId = err.responseJSON?.errorId;
    return typeof errorId === 'string' && errorId
      ? t('%s (Error ID: %s)', detail, errorId)
      : detail;
  }
  if (detail && typeof detail === 'object' && 'message' in detail) {
    const message = (detail as {message?: unknown}).message;
    if (typeof message === 'string' && message.trim()) {
      return message;
    }
  }

  const nonFieldErrors =
    err.responseJSON?.non_field_errors ?? err.responseJSON?.nonFieldErrors;
  if (Array.isArray(nonFieldErrors) && typeof nonFieldErrors[0] === 'string') {
    return nonFieldErrors[0];
  }

  switch (err.status) {
    case 429:
      return t(
        'API requests have been temporarily rate-limited. Please wait a few minutes and try again.'
      );
    case 401:
      return t('You need to sign in to do this.');
    case 403:
      return t('You do not have permission to do this.');
    case 404:
      return t('The requested data could not be found.');
    case 500:
      return t('The server encountered an error while processing this request.');
    case 502:
    case 503:
      return t(
        'The server is temporarily unavailable. Please try again in a few moments.'
      );
    case 504:
      return t('The request timed out. Please try again.');
    default:
      return fallback;
  }
}
