import {Fragment} from 'react';

import {EntityHeader} from '@sentry/scraps/entityHeader';

import {EventMessage} from 'sentry/components/events/eventMessage';
import {useFeedbackSDKIntegration} from 'sentry/components/feedbackButton/useFeedbackSDKIntegration';
import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import {t} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {AI_DETECTED_ISSUE_TYPES, IssueType} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {stripAnsi} from 'sentry/utils/ansiEscapeCodes';
import {getMessage, getTitle} from 'sentry/utils/events';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';
import {TopBar} from 'sentry/views/navigation/topBar';

import {GroupActionBar} from './groupActionBar';
import {
  getGroupStatItems,
  getGroupTitleTags,
  useGroupMetadataItems,
} from './groupEntityHeaderItems';
import {useIssueIdBreadcrumbItem} from './issueIdBreadcrumb';

interface GroupHeaderProps {
  event: Event | null;
  group: Group;
  project: Project;
}

export function GroupHeader({event, group, project}: GroupHeaderProps) {
  const location = useLocation();
  const organization = useOrganization();
  const {baseUrl} = useGroupDetailsRoute();

  const {sort: _sort, ...query} = location.query;
  const useGetMaxRetentionDays =
    getOverride('react-hook:use-get-max-retention-days') ?? (() => MAX_PICKABLE_DAYS);
  const maxRetentionDays = useGetMaxRetentionDays(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const userCountPeriod = maxRetentionDays ? `(${maxRetentionDays}d)` : '(30d)';
  const {title: primaryTitle = ''} = getTitle(group);
  const issueTypeConfig = getConfigForIssueType(group, project);

  const issueItem = useIssueIdBreadcrumbItem({project, group});
  const metadataItems = useGroupMetadataItems({group, project});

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
      <EntityHeader
        title={{
          type: 'text',
          label: t('Issue'),
          value: stripAnsi(primaryTitle),
          tags: getGroupTitleTags({
            hasErrorUpsampling: project.features.includes('error-upsampling'),
            isAIDetectedIssue: AI_DETECTED_ISSUE_TYPES.has(group.issueType),
          }),
        }}
        subtitle={
          <EventMessage
            level={group.level}
            message={getMessage(group)}
            type={group.type}
          />
        }
        stats={{
          label: t('Issue stats'),
          items: getGroupStatItems({
            baseUrl,
            eventAndUserCountsEnabled: issueTypeConfig.eventAndUserCounts.enabled,
            eventCount: group.count,
            search: location.search,
            userCount: group.userCount,
            userCountPeriod,
          }),
        }}
        metadata={{label: t('Issue properties'), items: metadataItems}}
      />
      <GroupActionBar group={group} project={project} event={event} />
    </Fragment>
  );
}

function HeaderActions({group}: {group: Group}) {
  const {feedback} = useFeedbackSDKIntegration();

  const isAIDetectedIssue = AI_DETECTED_ISSUE_TYPES.has(group.issueType);
  const hasFeedbackForm =
    group.issueType === IssueType.QUERY_INJECTION_VULNERABILITY ||
    group.issueType === IssueType.PERFORMANCE_N_PLUS_ONE_API_CALLS ||
    isAIDetectedIssue;
  const feedbackSource =
    group.issueType === IssueType.QUERY_INJECTION_VULNERABILITY
      ? 'issue_details_query_injection'
      : isAIDetectedIssue
        ? 'issue_details_ai_detected'
        : 'issue_details_n_plus_one_api_calls';
  const feedbackOptions = {
    messagePlaceholder: t('Please provide feedback on the issue Sentry detected.'),
    tags: {'feedback.source': feedbackSource},
  };
  const feedbackLabel = t('Give feedback on the issue Sentry detected');

  if (hasFeedbackForm && feedback) {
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
