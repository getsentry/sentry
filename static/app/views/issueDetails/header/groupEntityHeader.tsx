import type {Location} from 'history';

import {EntityHeader} from '@sentry/scraps/entityHeader';

import {EventMessage} from 'sentry/components/events/eventMessage';
import {MAX_PICKABLE_DAYS} from 'sentry/constants';
import {t} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import {AI_DETECTED_ISSUE_TYPES, IssueType, type Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {stripAnsi} from 'sentry/utils/ansiEscapeCodes';
import {getMessage, getTitle} from 'sentry/utils/events';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';

import {
  getGroupStatItems,
  getGroupTitleTags,
  useGroupMetadataItems,
} from './groupEntityHeaderItems';

interface GroupEntityHeaderProps {
  group: Group;
  project: Project;
  issueLocation?: Pick<Location, 'pathname' | 'query' | 'search'>;
  linkTitle?: boolean;
}

export function GroupEntityHeader({
  group,
  project,
  issueLocation,
  linkTitle,
}: GroupEntityHeaderProps) {
  const {baseUrl} = useGroupDetailsRoute();
  const useGetMaxRetentionDays =
    getOverride('react-hook:use-get-max-retention-days') ?? (() => MAX_PICKABLE_DAYS);
  const maxRetentionDays = useGetMaxRetentionDays(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  const userCountPeriod = maxRetentionDays ? `(${maxRetentionDays}d)` : '(30d)';
  const {title: primaryTitle = ''} = getTitle(group);
  const issueTypeConfig = getConfigForIssueType(group, project);
  // Session health occurrences describe cohorts and carry no user identity.
  const userCountEnabled =
    group.issueType !== IssueType.SESSION_HEALTH_REGRESSION &&
    group.issueType !== IssueType.SESSION_HEALTH;

  const metadataItems = useGroupMetadataItems({
    group,
    project,
    query: issueLocation?.query,
  });

  return (
    <EntityHeader
      title={{
        ...(linkTitle ? {type: 'link', to: baseUrl} : {type: 'text'}),
        label: t('Issue'),
        value: stripAnsi(primaryTitle),
        tags: getGroupTitleTags({
          hasErrorUpsampling: Boolean(project.features?.includes('error-upsampling')),
          isAIDetectedIssue: AI_DETECTED_ISSUE_TYPES.has(group.issueType),
        }),
      }}
      subtitle={
        <EventMessage level={group.level} message={getMessage(group)} type={group.type} />
      }
      stats={{
        label: t('Issue stats'),
        items: getGroupStatItems({
          baseUrl,
          eventAndUserCountsEnabled: issueTypeConfig.eventAndUserCounts.enabled,
          eventCount: group.count,
          location: issueLocation ?? {pathname: baseUrl, query: {}, search: ''},
          userCount: group.userCount,
          userCountEnabled,
          userCountPeriod,
        }),
      }}
      metadata={{label: t('Issue properties'), items: metadataItems}}
    />
  );
}
