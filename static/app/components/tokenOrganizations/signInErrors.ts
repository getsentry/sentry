import {SUDO_REQUIRED} from 'sentry/constants/apiErrorCodes';
import {RequestError} from 'sentry/utils/requestError/requestError';

function getErrorCode(error: unknown): unknown {
  const detail = error instanceof RequestError ? error.responseJSON?.detail : undefined;
  return typeof detail === 'object' ? detail?.code : undefined;
}

/** The user closed the prompt for their password. */
export function isSudoCanceled(error: unknown) {
  return getErrorCode(error) === SUDO_REQUIRED;
}

/** The user has no password to confirm, so they have to sign in again. */
export function isRecentSignInRequired(error: unknown) {
  return getErrorCode(error) === 'recent-sign-in-required';
}
