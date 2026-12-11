import {memo, useCallback, useEffect, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconClose} from '@sentry/icons/close';
import {IconSeer} from '@sentry/icons/seer';

import {Alert} from '@sentry/scraps/alert';
import {FeatureBadge} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {t} from 'sentry/locale';
import {MarkedText} from 'sentry/utils/marked/markedText';
import {TOP_BAR_HEIGHT_CSS_VAR} from 'sentry/views/navigation/constants';
import type {PendingUserInput, Block} from 'sentry/views/seerExplorer/types';

import {DashboardChatBlock} from './dashboardChatBlock';

// Shrinks on short viewports so the panel's header, with its collapse toggle,
// stays below the sticky dashboard controls instead of sliding under them.
// The 400px covers those controls plus the panel's own header, input, and margin.
const CHAT_HISTORY_MAX_HEIGHT = `clamp(120px, 100dvh - var(${TOP_BAR_HEIGHT_CSS_VAR}, 0px) - 400px, 500px)`;

export type WidgetError = {errorMessage: string; widgetTitle: string};

interface DashboardChatPanelProps {
  blocks: Block[];
  isUpdating: boolean;
  onSend: (message: string) => void;
  isError?: boolean;
  pendingUserInput?: PendingUserInput | null;
  showWarningMessage?: boolean;
  widgetErrors?: WidgetError[];
}

export function DashboardChatPanel({
  blocks,
  pendingUserInput,
  onSend,
  isUpdating,
  isError,
  widgetErrors,
  showWarningMessage,
}: DashboardChatPanelProps) {
  const theme = useTheme();
  const [inputValue, setInputValue] = useState('');
  const [isHistoryExpanded, setIsHistoryExpanded] = useState(true);
  const textAreaRef = useRef<HTMLTextAreaElement>(null);
  const chatContainerRef = useRef<HTMLDivElement>(null);
  const [warningMessageDismissed, setWarningMessageDismissed] = useState(false);

  // Expand history automatically when updating triggered by user input
  useEffect(() => {
    if (isUpdating) {
      // oxlint-disable-next-line react/set-state-in-effect
      setIsHistoryExpanded(true);
    }
  }, [isUpdating]);

  // Scroll chat to bottom when new blocks arrive or pending input appears
  useEffect(() => {
    if (chatContainerRef.current) {
      chatContainerRef.current.scrollTop = chatContainerRef.current.scrollHeight;
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [blocks.length, pendingUserInput, widgetErrors?.length]);

  const handleSubmit = useCallback(() => {
    const trimmed = inputValue.trim();
    if (!trimmed || isUpdating) {
      return;
    }
    onSend(trimmed);
    setInputValue('');

    // Reset textarea height
    if (textAreaRef.current) {
      textAreaRef.current.style.height = 'auto';
    }
  }, [inputValue, isUpdating, onSend]);

  // Handle Enter key press to send message
  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      handleSubmit();
    }
  };

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInputValue(e.target.value);

    // Auto-resize textarea
    const textarea = e.target;
    textarea.style.height = 'auto';
    textarea.style.height = `${Math.min(textarea.scrollHeight, 120)}px`;
  };

  const hasHistory = blocks.length > 0;

  return (
    <Container
      position="sticky"
      bottom={0}
      borderColor="primary"
      radius="md"
      maxWidth="800px"
      width="100%"
      background="primary"
      margin="0 auto"
      // Sit above dashboard widgets/tiles, but below dropdown menus (e.g. Add Widget)
      // so they aren't hidden behind the chat panel when it overlaps them.
      style={{zIndex: theme.zIndex.dropdown - 1, marginBottom: theme.space['2xl']}}
    >
      <Flex justify="between">
        <ChatHistoryToggle
          onClick={() => setIsHistoryExpanded(prev => !prev)}
          aria-expanded={isHistoryExpanded}
          variant="transparent"
          disabled={!hasHistory}
        >
          <Flex align="center" gap="sm">
            <IconSeer size="sm" />
            {t('Conversation')} ({blocks.length})
            {hasHistory && (
              <IconChevron direction={isHistoryExpanded ? 'down' : 'up'} size="xs" />
            )}
          </Flex>
        </ChatHistoryToggle>
        <Container padding="md xl">
          <FeatureBadge type="beta" />
        </Container>
      </Flex>
      {showWarningMessage && !isUpdating && hasHistory && !warningMessageDismissed && (
        <Container padding="md">
          <Alert.Container>
            <Alert
              variant="muted"
              showIcon
              trailingItems={
                <Button
                  aria-label="Dismiss"
                  icon={<IconClose />}
                  size="xs"
                  onClick={() => setWarningMessageDismissed(true)}
                />
              }
            >
              {t(
                'Double check your whole dashboard before saving, edits from this conversation are AI-generated and may not be perfect'
              )}
            </Alert>
          </Alert.Container>
        </Container>
      )}
      {hasHistory && isHistoryExpanded && (
        <ChatHistory
          ref={chatContainerRef}
          blocks={blocks}
          pendingUserInput={pendingUserInput}
          isError={isError}
          widgetErrors={widgetErrors}
        />
      )}
      <InputGroup>
        <Container padding="md">
          <InputGroup.TextArea
            ref={textAreaRef}
            value={inputValue}
            onChange={handleInputChange}
            onKeyDown={handleKeyDown}
            placeholder={
              isUpdating
                ? t('Updating dashboard...')
                : t('Ask Seer to modify this dashboard...')
            }
            disabled={isUpdating}
            rows={1}
            style={{resize: 'none', overflow: 'hidden'}}
          />
        </Container>
      </InputGroup>
    </Container>
  );
}

const ChatHistory = memo(function ChatHistoryInner({
  ref,
  blocks,
  pendingUserInput,
  isError,
  widgetErrors,
}: {
  blocks: Block[];
  ref: React.Ref<HTMLDivElement>;
  isError?: boolean;
  pendingUserInput?: PendingUserInput | null;
  widgetErrors?: WidgetError[];
}) {
  return (
    <Container
      ref={ref}
      maxHeight={CHAT_HISTORY_MAX_HEIGHT}
      overflowY="auto"
      overflowX="hidden"
      borderTopColor="primary"
    >
      <Stack>
        {blocks.map((block, index) => (
          <DashboardChatBlock key={block.id} block={block} blockIndex={index} />
        ))}
        {pendingUserInput && pendingUserInput.data.questions?.length > 0 && (
          <ChatMessageContainer padding="xl">
            <MarkedText text={pendingUserInput.data.questions[0].question} inline />
          </ChatMessageContainer>
        )}
        {isError && (
          <ChatMessageContainer padding="xl">
            <Alert.Container>
              <Alert variant="warning" showIcon>
                {t(
                  'An error was encountered while generating the dashboard. Please resubmit your prompt to try again.'
                )}
              </Alert>
            </Alert.Container>
          </ChatMessageContainer>
        )}
        {widgetErrors && widgetErrors.length > 0 && (
          <ChatMessageContainer padding="xl">
            <Alert.Container>
              <Alert variant="warning" showIcon>
                {t('Some widgets encountered errors. You can ask Seer to fix them.')}
                <ul>
                  {widgetErrors.map(({widgetTitle, errorMessage}) => (
                    <li key={`${widgetTitle}:${errorMessage}`}>
                      <strong>{widgetTitle}</strong>: {errorMessage}
                    </li>
                  ))}
                </ul>
              </Alert>
            </Alert.Container>
          </ChatMessageContainer>
        )}
      </Stack>
    </Container>
  );
});

const ChatHistoryToggle = styled(Button)`
  &:hover {
    color: ${p => p.theme.tokens.content.primary};
    background-color: ${p => p.theme.tokens.background.primary};
  }
`;

const ChatMessageContainer = styled(Container)`
  padding: ${p => p.theme.space.xl};
  padding-left: 40px;
`;
