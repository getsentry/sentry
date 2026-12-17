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
  // We send no timestamp, because the investigation can be days older than its latest
  // run, and the trace view only widens an empty search when the link has none.
  return `https://sentry.io/organizations/sentry/explore/traces/trace/${encodeURIComponent(traceId)}/`;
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

const SOURCE_TYPE_LABELS: Partial<Record<string, string>> = {
  detector: t('Detector'),
  manual: t('Manual investigation'),
  metric_open_period: t('Breached metric'),
};

export function formatSourceType(sourceType: string) {
  return SOURCE_TYPE_LABELS[sourceType] ?? sourceType.replaceAll('_', ' ');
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
