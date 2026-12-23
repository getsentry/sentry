import {Fragment} from 'react';

import {useFeedbackSDKIntegration} from 'sentry/components/feedbackButton/useFeedbackSDKIntegration';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {AI_DETECTED_ISSUE_TYPES, IssueType} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

import {GroupActionBar} from './groupActionBar';
import {GroupEntityHeader} from './groupEntityHeader';
import {useIssueIdBreadcrumbItem} from './issueIdBreadcrumb';

interface GroupHeaderProps {
  event: Event | null;
  group: Group;
  project: Project;
}

export function GroupHeader({event, group, project}: GroupHeaderProps) {
  const location = useLocation();
  const organization = useOrganization();

  const {sort: _sort, ...query} = location.query;
  const issueItem = useIssueIdBreadcrumbItem({project, group});

  return (
    <Fragment>
      <TopBar.Slot
        name="breadcrumbs"
        title={issueItem}
        items={[
          {
            type: 'link',
            label: t('Issues'),
            to: {pathname: `/organizations/${organization.slug}/issues/`, query},
          },
        ]}
      />
      <HeaderActions group={group} />
      <GroupEntityHeader group={group} project={project} issueLocation={location} />
      <GroupActionBar group={group} project={project} event={event} />
    </Fragment>
  );
}

function HeaderActions({group}: {group: Group}) {
  const {feedback} = useFeedbackSDKIntegration();

  const feedbackSource = getIssueFeedbackSource(group);
  const feedbackOptions = {
    messagePlaceholder: t('Please provide feedback on the issue Sentry detected.'),
    tags: {'feedback.source': feedbackSource},
  };
  const feedbackLabel = t('Give feedback on the issue Sentry detected');

  if (feedbackSource && feedback) {
    return (
      <TopBar.Slot
        name="feedback"
        feedbackOptions={feedbackOptions}
        aria-label={feedbackLabel}
      />
    );
  }

  return null;
}

/**
 * Returns the `feedback.source` tag for issue types that ask for feedback in
 * the top bar, or null when the issue type does not.
 */
function getIssueFeedbackSource(group: Group): string | null {
  if (AI_DETECTED_ISSUE_TYPES.has(group.issueType)) {
    return 'issue_details_ai_detected';
  }

  switch (group.issueType) {
    case IssueType.QUERY_INJECTION_VULNERABILITY:
      return 'issue_details_query_injection';
    case IssueType.PERFORMANCE_N_PLUS_ONE_API_CALLS:
      return 'issue_details_n_plus_one_api_calls';
    default:
      return getConfigForIssueType(group, group.project).showFeedbackWidget
        ? `issue_details_${group.issueType}`
        : null;
  }
}
