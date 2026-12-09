import {Link} from '@sentry/scraps/link';

import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {useOrganization} from 'sentry/utils/useOrganization';

import type {GroupIntegrationIssueResult} from './hooks/types';
import {LinkedIssueRows} from './linkedIssueRows';

export function ExternalIssueListContent({
  integrations,
  isLoading,
  linkedIssues,
}: GroupIntegrationIssueResult) {
  const organization = useOrganization();

  if (isLoading) {
    return <Placeholder height="34px" />;
  }

  const hasLinkedIssuesOrIntegrations = integrations.length || linkedIssues.length;
  if (!hasLinkedIssuesOrIntegrations) {
    return (
      <Link to={`/settings/${organization.slug}/integrations/?category=issue%20tracking`}>
        {t('Track this issue in Jira, GitHub, etc.')}
      </Link>
    );
  }

  return linkedIssues.length > 0 ? <LinkedIssueRows linkedIssues={linkedIssues} /> : null;
}
