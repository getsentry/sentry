import {t} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {InvestigationDetail, InvestigationListItem} from './types';

export function getInvestigationsPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/seer/investigations/`);
}

export function getInvestigationPath(organizationSlug: string, investigationId: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/seer/investigations/${investigationId}/`
  );
}

/**
 * Seer's agents report their traces to the `sentry` organization, so the link
 * leaves the current one.
 */
export function getInvestigationAgentTraceUrl(investigation: InvestigationDetail) {
  const traceId = investigation.workflowReport?.traceId;
  if (!traceId) {
    return null;
  }
  // Without a timestamp, the trace view only searches a recent default period.
  const timestamp = Math.floor(Date.parse(investigation.dateCreated) / 1000);
  return `https://sentry.io/organizations/sentry/explore/traces/trace/${encodeURIComponent(traceId)}/?timestamp=${timestamp}`;
}

/** The saved title, or the one a Seer workflow is still writing. */
export function getInvestigationDisplayTitle(investigation: InvestigationDetail) {
  return investigation.workflowReport?.titlePreview ?? investigation.title;
}

/** Why "Rename" is unavailable, if it is. */
export function getRenameDisabledReason(
  investigation: Pick<InvestigationListItem, 'status'>
) {
  return investigation.status === 'archived'
    ? t("Archived investigations can't be renamed")
    : undefined;
}

export function formatSourceType(sourceType: string) {
  if (sourceType === 'metric_open_period') {
    return t('Breached metric');
  }
  if (sourceType === 'manual') {
    return t('Manual investigation');
  }
  return sourceType.replaceAll('_', ' ');
}

export function useInvestigationsEnabled() {
  const organization = useOrganization({allowNull: true});
  return (
    !!organization?.openMembership && organization.features.includes('investigations')
  );
}

export function getActorName(user: {email: string; name: string}) {
  return user.name || user.email;
}
