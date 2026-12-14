import type {TimeSince} from 'sentry/components/timeSince';
import {
  GroupActivityType,
  type Group,
  type GroupActivity,
  type GroupActivityInvestigationStarted,
} from 'sentry/types/group';

import type {ActivityFeedItem} from './activityFeedItem';
import {InvestigationNotebookPreview} from './investigationNotebookPreview';
import {ActivityLine} from '.';

export function isInvestigationStartedActivity(
  activity: GroupActivity
): activity is GroupActivityInvestigationStarted {
  return activity.type === GroupActivityType.INVESTIGATION_STARTED;
}

export function ActivityLineInvestigationStarted({
  activity,
  group,
  item,
  variant,
  timestampUnitStyle,
}: {
  activity: GroupActivityInvestigationStarted;
  group: Group;
  item: ActivityFeedItem;
  variant: 'compact' | 'full';
  timestampUnitStyle?: React.ComponentProps<typeof TimeSince>['unitStyle'];
}) {
  const {investigation} = activity.data;

  return (
    <ActivityLine item={item} group={group} timestampUnitStyle={timestampUnitStyle}>
      {item.body}
      {variant === 'full' && investigation ? (
        <InvestigationNotebookPreview investigation={investigation} />
      ) : null}
    </ActivityLine>
  );
}
