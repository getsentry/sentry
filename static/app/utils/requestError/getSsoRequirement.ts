import {RequestError} from './requestError';

export interface SsoRequirement {
  loginUrl: string;
  organizationSlug: string;
}

/**
 * Returns where to log in when a request failed because an organization requires SSO,
 * or undefined for any other error. Login continues to `returnTo`.
 */
export function getSsoRequirement(
  error: unknown,
  returnTo: string
): SsoRequirement | undefined {
  const detail = error instanceof RequestError ? error.responseJSON?.detail : undefined;
  if (typeof detail !== 'object' || detail.code !== 'sso-required') {
    return undefined;
  }

  const extra = 'extra' in detail ? detail.extra : undefined;
  if (!extra || typeof extra !== 'object') {
    return undefined;
  }

  const {loginUrl, organizationSlug} = extra as Record<string, unknown>;
  if (typeof loginUrl !== 'string' || typeof organizationSlug !== 'string') {
    return undefined;
  }

  try {
    // The login URL is absolute for an organization on its own domain, so the return
    // URL must be absolute too.
    const url = new URL(loginUrl, window.location.origin);
    url.searchParams.set('next', new URL(returnTo, window.location.origin).toString());
    return {loginUrl: url.toString(), organizationSlug};
  } catch {
    return undefined;
  }
}
