import {useMemo, useState} from 'react';
import {IconChat} from '@sentry/icons/chat';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';

import {CollapsibleChatRow} from 'sentry/components/ai/chat/collapsibleContent';
import {TurnMeta, TurnMetaValue} from 'sentry/components/ai/chat/turnMeta';
import {Count} from 'sentry/components/count';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t, tct} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useConversation} from 'sentry/views/explore/conversations/hooks/useConversation';
import {
  extractMessagesFromNodes,
  type SubConversationCall,
} from 'sentry/views/explore/conversations/utils/conversationMessages';
import {getConversationDetailUrl} from 'sentry/views/explore/conversations/utils/urlParams';
import {LLMCosts} from 'sentry/views/insights/pages/agents/components/llmCosts';

import type {RenderTranscriptMessages} from './subAgentRow';
import {ToolTag} from './toolTag';

interface SubConversationRowProps {
  call: SubConversationCall;
  renderMessages: RenderTranscriptMessages;
}

/**
 * A sub-conversation as a collapsed row laid out like a sub-agent's: its agent,
 * tokens and first input, with its cost and duration on the right. Expanding it
 * loads its transcript, which renders read-only since its spans belong to
 * another conversation.
 */
export function SubConversationRow({call, renderMessages}: SubConversationRowProps) {
  const organization = useOrganization();
  const {conversation} = call;
  // Opening a row loads another conversation, so neither expand all nor the
  // selection opens it.
  const [isOpen, setIsOpen] = useState(false);
  // The body stays mounted once opened, so closing and reopening doesn't reload it.
  const [hasOpened, setHasOpened] = useState(false);
  const preview = conversation.title || conversation.firstInput;

  return (
    <CollapsibleChatRow
      open={isOpen}
      title={
        <Flex align="center" gap="sm" minWidth={0}>
          <Flex flexShrink={0}>
            <IconChat size="md" variant="muted" />
          </Flex>
          <ToolTag name={call.name} hasError={call.hasError} />
          {conversation.totalTokens > 0 && (
            <Text size="xs" variant="muted" wrap="nowrap">
              {tct('[count] tokens', {count: <Count value={conversation.totalTokens} />})}
            </Text>
          )}
          {!isOpen && preview && (
            <Text size="xs" monospace variant="muted" ellipsis>
              {preview}
            </Text>
          )}
        </Flex>
      }
      meta={
        <TurnMeta
          metric={
            conversation.totalCost ? (
              <TurnMetaValue>
                <LLMCosts cost={conversation.totalCost} />
              </TurnMetaValue>
            ) : null
          }
          duration={call.duration}
        />
      }
      onOpenChange={open => {
        setIsOpen(open);
        setHasOpened(previous => previous || open);
        trackAnalytics('conversations.detail.expand-sub-conversation', {
          organization,
          expanded: open,
        });
      }}
    >
      {hasOpened && (
        // Search skips this subtree: its spans can't be selected here.
        <Container
          padding="xs 0 xs sm"
          data-sub-conversation={conversation.conversationId}
        >
          <Container borderLeftColor="secondary" paddingLeft="md">
            <SubConversationTranscript call={call} renderMessages={renderMessages} />
          </Container>
        </Container>
      )}
    </CollapsibleChatRow>
  );
}

function SubConversationTranscript({call, renderMessages}: SubConversationRowProps) {
  const organization = useOrganization();
  const {conversation} = call;
  const projects = conversation.projectId === null ? undefined : [conversation.projectId];
  const {nodes, isLoading, error, hasNextPage, isFetchingNextPage, loadNextPage} =
    useConversation({
      conversationId: conversation.conversationId,
      startTimestamp: conversation.startTimestamp,
      endTimestamp: conversation.endTimestamp,
      projects,
      autoFetchAll: false,
    });
  const messages = useMemo(() => extractMessagesFromNodes(nodes), [nodes]);
  const nodeMap = useMemo(() => new Map(nodes.map(node => [node.id, node])), [nodes]);

  if (isLoading) {
    return <LoadingIndicator mini />;
  }

  if (error) {
    return (
      <Text size="sm" variant="muted">
        {t('Failed to load this sub-conversation.')}
      </Text>
    );
  }

  return (
    <Stack gap="sm">
      {messages.length > 0 ? (
        renderMessages(messages, null, nodeMap)
      ) : (
        <Text size="sm" variant="muted">
          {t('No messages were captured in this sub-conversation.')}
        </Text>
      )}
      <Flex align="center" gap="md">
        {hasNextPage && (
          <Button size="xs" busy={isFetchingNextPage} onClick={loadNextPage}>
            {t('Load more')}
          </Button>
        )}
        <Link
          to={getConversationDetailUrl(organization.slug, {
            conversationId: conversation.conversationId,
            start: conversation.startTimestamp,
            end: conversation.endTimestamp,
            projects,
            referrer: 'conversation-tree-child',
          })}
        >
          <Text size="sm">{t('Open conversation')}</Text>
        </Link>
      </Flex>
    </Stack>
  );
}
