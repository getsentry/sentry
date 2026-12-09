import {lazy, Suspense} from 'react';

import type {TimeSince} from 'sentry/components/timeSince';
import {
  GroupActivityType,
  type Group,
  type GroupActivity,
  type GroupActivityInvestigationStarted,
} from 'sentry/types/group';

import type {ActivityFeedItem} from './activityFeedItem';
import {ActivityLine} from '.';

// Only the standalone feed shows the preview, and only for investigation activity.
const LazyInvestigationNotebookPreview = lazy(() =>
  import('./investigationNotebookPreview').then(module => ({
    default: module.InvestigationNotebookPreview,
  }))
);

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
        <Suspense fallback={null}>
          <LazyInvestigationNotebookPreview investigation={investigation} />
        </Suspense>
      ) : null}
    </ActivityLine>
  );
}
