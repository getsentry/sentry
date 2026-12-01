import {MessageRow, UserMessage} from '@sentry/scraps/chat';

import {isPrIterationBlock} from 'sentry/components/events/autofix/useExplorerAutofix';
import {
  FeedbackList,
  parseFeedback,
} from 'sentry/components/events/autofix/v3/feedbackList';

import type {UserBlockProps} from './shared';

export function UserBlock({block}: UserBlockProps) {
  if (isPrIterationBlock(block)) {
    return <PrFeedbackNotice block={block} />;
  }
  return (
    <MessageRow from="user">
      <UserMessage>{block.message.content ?? ''}</UserMessage>
    </MessageRow>
  );
}

function PrFeedbackNotice({block}: UserBlockProps) {
  const metadata = block.message.metadata;
  const items = metadata?.feedback
    ? parseFeedback(metadata.feedback).map(item => ({...item, timestamp: undefined}))
    : [];
  return (
    <MessageRow from="assistant" density="compact" data-test-id="pr-feedback-notice">
      <FeedbackList items={items} />
    </MessageRow>
  );
}
