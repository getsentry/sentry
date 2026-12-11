import {t} from 'sentry/locale';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {InvestigationDetail} from './types';

export function getInvestigationsPath(organizationSlug: string) {
  return normalizeUrl(`/organizations/${organizationSlug}/seer/investigations/`);
}

export function getInvestigationPath(organizationSlug: string, investigationId: string) {
  return normalizeUrl(
    `/organizations/${organizationSlug}/seer/investigations/${investigationId}/`
  );
}

/** The saved title, or the one a Seer workflow is still writing. */
export function getInvestigationDisplayTitle(investigation: InvestigationDetail) {
  return investigation.workflowReport?.titlePreview ?? investigation.title;
}

/**
 * Why "Rename" is unavailable, if it is. A workflow overwrites the title when
 * it finishes, so a rename while it runs would be lost.
 */
export function getRenameDisabledReason(
  investigation: Pick<InvestigationDetail, 'status' | 'workflowReport' | 'workflowStatus'>
) {
  if (investigation.status === 'archived') {
    return t("Archived investigations can't be renamed");
  }
  const workflowStatus =
    investigation.workflowReport?.status ?? investigation.workflowStatus;
  const isWritingTitle =
    workflowStatus === 'pending' ||
    workflowStatus === 'running' ||
    Boolean(investigation.workflowReport?.titlePreview);
  return isWritingTitle ? t('Seer is still writing the title') : undefined;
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
