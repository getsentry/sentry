import {Fragment} from 'react';

import {UserAvatar} from '@sentry/scraps/avatar';
import {MessageRow, UserMessage} from '@sentry/scraps/chat';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {isPrIterationBlock} from 'sentry/components/events/autofix/useExplorerAutofix';
import {t} from 'sentry/locale';
import {userDisplayName} from 'sentry/utils/formatters';
import {useUserFromId} from 'sentry/utils/useUserFromId';
import {FeedbackList, parseFeedback} from 'sentry/views/seer/autofix/feedbackList';
import {getBlockChatPrompt} from 'sentry/views/seerExplorer/chatPrompt';

import {ChatPromptMessage} from './chatPrompt';
import type {UserBlockProps} from './shared';

export function UserBlock({block}: UserBlockProps) {
  if (isPrIterationBlock(block)) {
    return <PrFeedbackNotice block={block} />;
  }
  const chatPrompt = getBlockChatPrompt(block);
  return (
    <Fragment>
      {chatPrompt ? <ChatPromptMessage text={chatPrompt.text} /> : null}
      <MessageRow from="user">
        <Stack align="end" gap="xs">
          <UserMessage>{block.message.content ?? ''}</UserMessage>
          {block.author_user_id === undefined ? null : (
            <AuthorBadge userId={block.author_user_id} queued={block.queued} />
          )}
        </Stack>
      </MessageRow>
    </Fragment>
  );
}

function AuthorBadge({userId, queued}: {userId: number; queued?: boolean}) {
  const {data: user} = useUserFromId({id: userId});
  if (!user) {
    return null;
  }
  return (
    <Flex align="center" gap="xs">
      <UserAvatar user={user} size={16} />
      <Text size="xs" variant="muted">
        {queued ? t('%s · Queued', userDisplayName(user)) : userDisplayName(user)}
      </Text>
    </Flex>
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
