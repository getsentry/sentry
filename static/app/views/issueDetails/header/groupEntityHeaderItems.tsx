import {IconAttachment} from '@sentry/icons/attachment';
import {IconMegaphone} from '@sentry/icons/megaphone';
import {IconPlay} from '@sentry/icons/play';
import {IconSeer} from '@sentry/icons/seer';
import {keepPreviousData} from '@tanstack/react-query';
import type {Location, Query} from 'history';

import {FeatureBadge, Tag} from '@sentry/scraps/badge';
import type {
  EntityHeaderMetadataItemProps,
  EntityHeaderStatProps,
} from '@sentry/scraps/entityHeader';
import {InfoText} from '@sentry/scraps/info';
import {ExternalLink} from '@sentry/scraps/link';

import {isIssueQuickFixable} from 'sentry/components/events/autofix/utils';
import {getBadgeProperties} from 'sentry/components/group/inboxBadges/statusBadge';
import {t, tct} from 'sentry/locale';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {getTitle} from 'sentry/utils/events';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {parseLinkHeader} from 'sentry/utils/parseLinkHeader';
import {useReplayCountForIssues} from 'sentry/utils/replayCount/useReplayCountForIssues';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {areAiFeaturesAllowed} from 'sentry/utils/seer/areAiFeaturesAllowed';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {makeDistributionsDrawerLocation} from 'sentry/views/issueDetails/groupDistributions/distributionsDrawerQuery';
import {useGroupEventAttachments} from 'sentry/views/issueDetails/groupEventAttachments/useGroupEventAttachments';
import {Tab, TabPaths} from 'sentry/views/issueDetails/types';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';

const MAX_REPLAY_COUNT = 50;

export function getGroupTitleTags({
  hasErrorUpsampling,
  isAIDetectedIssue,
}: {
  hasErrorUpsampling: boolean;
  isAIDetectedIssue: boolean;
}) {
  return [
    isAIDetectedIssue ? <FeatureBadge key="new" type="new" /> : null,
    hasErrorUpsampling ? (
      <Tag key="upsampled" variant="muted">
        <InfoText
          title={t(
            'Error counts on this page have been upsampled based on your sampling rate.'
          )}
        >
          {t('Errors Upsampled')}
        </InfoText>
      </Tag>
    ) : null,
  ];
}

function countValue(count: number | string): EntityHeaderStatProps['value'] {
  return {
    type: 'text',
    content: formatAbbreviatedNumber(count),
    tooltip: Number(count).toLocaleString(),
  };
}

export function getGroupStatItems({
  baseUrl,
  eventAndUserCountsEnabled,
  eventCount,
  location,
  userCount,
  userCountPeriod,
}: {
  baseUrl: string;
  eventAndUserCountsEnabled: boolean;
  eventCount: number | string;
  location: Pick<Location, 'pathname' | 'query' | 'search'>;
  userCount: number;
  userCountPeriod: string;
}): Array<EntityHeaderStatProps | null> {
  if (!eventAndUserCountsEnabled) {
    return [null, null];
  }

  const usersLabel = t('Users %s', userCountPeriod);

  return [
    {
      label: {
        type: 'link',
        content: t('Events (total)'),
        to: `${baseUrl}events/${location.search}`,
      },
      value: countValue(eventCount),
    },
    {
      label:
        userCount === 0
          ? usersLabel
          : {
              type: 'link',
              content: usersLabel,
              to: makeDistributionsDrawerLocation({location, tagKey: 'user'}),
            },
      value: countValue(userCount),
    },
  ];
}

export function getGroupMetadataItems({
  attachments,
  baseUrl,
  culprit,
  isQuickFixable,
  isUnhandled,
  query,
  replayCount,
  replaysEnabled,
  status,
  userFeedbackEnabled,
  userReportCount,
}: {
  attachments: {count: number; hasMore: boolean};
  baseUrl: string;
  culprit: string | null | undefined;
  isQuickFixable: boolean;
  isUnhandled: boolean;
  query: Query;
  replayCount: number;
  replaysEnabled: boolean;
  status: {status: string; tooltip?: string} | undefined;
  userFeedbackEnabled: boolean;
  userReportCount: number;
}): Array<EntityHeaderMetadataItemProps | null> {
  return [
    isUnhandled
      ? {type: 'text', label: t('Handling'), value: t('Unhandled'), variant: 'danger'}
      : null,
    status
      ? {
          type: 'text',
          label: t('Status'),
          value: status.status,
          tooltip: tct('[tooltip] [link:Learn more]', {
            tooltip: status.tooltip,
            link: (
              <ExternalLink href="https://docs.sentry.io/product/issues/states-triage/" />
            ),
          }),
        }
      : null,
    culprit ? {type: 'text', label: t('Location'), value: culprit} : null,
    attachments.count > 0 || attachments.hasMore
      ? {
          type: 'link',
          label: t('Attachments'),
          value: attachments.hasMore
            ? `${attachments.count}+`
            : String(attachments.count),
          leadingGraphic: <IconAttachment size="md" variant="muted" />,
          to: {pathname: `${baseUrl}${TabPaths[Tab.ATTACHMENTS]}`, query},
        }
      : null,
    userFeedbackEnabled && userReportCount > 0
      ? {
          type: 'link',
          label: t('User reports'),
          value: String(userReportCount),
          leadingGraphic: <IconMegaphone size="md" variant="muted" />,
          to: {pathname: `${baseUrl}${TabPaths[Tab.USER_FEEDBACK]}`},
        }
      : null,
    replaysEnabled && replayCount > 0
      ? {
          type: 'link',
          label: t('Replays'),
          value:
            replayCount > MAX_REPLAY_COUNT ? `${MAX_REPLAY_COUNT}+` : String(replayCount),
          leadingGraphic: <IconPlay size="md" variant="muted" />,
          to: {pathname: `${baseUrl}${TabPaths[Tab.REPLAYS]}`},
        }
      : null,
    isQuickFixable
      ? {
          type: 'text',
          label: t('Seer'),
          value: t('Quick Fix'),
          tooltip: t('Seer thinks this issue might be quick to fix'),
          leadingGraphic: <IconSeer size="md" variant="muted" />,
        }
      : null,
  ];
}

export function useGroupMetadataItems({
  group,
  project,
}: {
  group: Group;
  project: Project;
}) {
  const location = useLocation();
  const organization = useOrganization();
  const {baseUrl} = useGroupDetailsRoute();
  const issueTypeConfig = getConfigForIssueType(group, project);

  const attachments = useGroupEventAttachments({
    group,
    activeAttachmentsTab: 'all',
    options: {placeholderData: keepPreviousData, fetchAllAvailable: true},
  });
  const attachmentPagination = parseLinkHeader(attachments.pageLinks);

  const {getReplayCountForIssue} = useReplayCountForIssues({statsPeriod: '90d'});
  const replayCount = getReplayCountForIssue(group.id, group.issueCategory) ?? 0;
  useRouteAnalyticsParams({group_has_replay: replayCount > 0});

  return getGroupMetadataItems({
    attachments: {
      count: attachments.attachments.length,
      hasMore: Boolean(
        attachmentPagination.next?.results || attachmentPagination.previous?.results
      ),
    },
    baseUrl,
    culprit: getTitle(group).subtitle,
    isQuickFixable:
      areAiFeaturesAllowed(organization) && Boolean(isIssueQuickFixable(group)),
    isUnhandled: Boolean(group.isUnhandled),
    query: location.query,
    replayCount,
    replaysEnabled: issueTypeConfig.pages.replays.enabled,
    status: getBadgeProperties(group.status, group.substatus),
    userFeedbackEnabled: issueTypeConfig.pages.userFeedback.enabled,
    userReportCount: group.userReportCount,
  });
}
