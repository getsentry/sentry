import {useEffect, useEffectEvent} from 'react';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {FeedbackEmptyDetails} from 'sentry/components/feedback/details/feedbackEmptyDetails';
import {FeedbackErrorDetails} from 'sentry/components/feedback/details/feedbackErrorDetails';
import {useFeedbackSlug} from 'sentry/components/feedback/useFeedbackSlug';
import {useFetchFeedbackData} from 'sentry/components/feedback/useFetchFeedbackData';
import {Placeholder} from 'sentry/components/placeholder';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {isAgentFeedback} from 'sentry/utils/feedback/isAgentFeedback';
import {useOrganization} from 'sentry/utils/useOrganization';

import {FeedbackItem} from './feedbackItem';

interface Props {
  onBackToList: () => void;
}

export function FeedbackItemLoader({onBackToList}: Props) {
  const organization = useOrganization();
  const [feedbackSlug] = useFeedbackSlug();
  const feedbackId = feedbackSlug?.feedbackId ?? '';

  const {issueResult, issueData, eventData, isEventPending} = useFetchFeedbackData({
    feedbackId,
  });

  // Only the event says whether an agent sent the feedback, so wait for it.
  const loadStatus = issueResult.isError
    ? 'error'
    : issueData && !isEventPending
      ? 'loaded'
      : 'pending';

  const trackLoadStatus = useEffectEvent((id: string, status: 'loaded' | 'error') => {
    if (status === 'error') {
      trackAnalytics('feedback.feedback-item-not-found', {organization, feedbackId: id});
    } else if (issueData) {
      trackAnalytics('feedback.feedback-item-rendered', {
        organization,
        is_agent: isAgentFeedback(issueData, eventData),
      });
    }
  });

  // Keyed on the status rather than the data, which every refetch and cache
  // update replaces, so each visit to a feedback is counted once. A cached
  // feedback opens already loaded, so the id has to count too.
  useEffect(() => {
    if (loadStatus !== 'pending') {
      trackLoadStatus(feedbackId, loadStatus);
    }
  }, [feedbackId, loadStatus]);

  // A refetch keeps showing the feedback, whose status may have changed in
  // another tab, rather than a placeholder.
  if (issueResult.isLoading) {
    return <Placeholder height="100%" />;
  }
  if (issueResult.isError) {
    return <FeedbackErrorDetails error={t('Unable to load feedback')} />;
  }
  if (!issueData) {
    return <FeedbackEmptyDetails />;
  }

  return (
    <ErrorBoundary
      customComponent={() => (
        <FeedbackErrorDetails error={t('Unable to load feedback')} />
      )}
    >
      <FeedbackItem
        eventData={eventData}
        feedbackItem={issueData}
        onBackToList={onBackToList}
      />
    </ErrorBoundary>
  );
}
