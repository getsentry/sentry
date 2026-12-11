import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {makeDistributionsDrawerUrl} from 'sentry/views/issueDetails/groupDistributions/distributionsDrawerQuery';

/**
 * There is no shared helper for issue event pathnames, so the embed builds them
 * here once and passes the results down.
 */
export function makeEventPathname({
  organizationSlug,
  issueId,
  eventId,
}: {
  eventId: string;
  issueId: string;
  organizationSlug: string;
}) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/issues/${issueId}/events/${eventId}/`
  );
}

export function makeIssueDistributionsUrl({
  organizationSlug,
  issueId,
}: {
  issueId: string;
  organizationSlug: string;
}) {
  return makeDistributionsDrawerUrl({
    issueUrl: normalizeUrl(`/organizations/${organizationSlug}/issues/${issueId}/`),
  });
}

export function makeIssueTagDistributionUrl({
  organizationSlug,
  issueId,
  tagKey,
}: {
  issueId: string;
  organizationSlug: string;
  tagKey: string;
}) {
  return makeDistributionsDrawerUrl({
    issueUrl: normalizeUrl(`/organizations/${organizationSlug}/issues/${issueId}/`),
    tagKey,
  });
}
