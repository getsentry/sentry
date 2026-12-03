import {useState} from 'react';
import {IconSeer} from '@sentry/icons/seer';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Markdown, type MarkdownProps} from '@sentry/scraps/markdown';
import {Separator} from '@sentry/scraps/separator';
import {Text} from '@sentry/scraps/text';

import type {SingleRunStop} from 'sentry/components/events/autofix/useExplorerAutofix';
import {t} from 'sentry/locale';

const sentenceSegmenter = new Intl.Segmenter(undefined, {granularity: 'sentence'});

function getFirstSentence(text: string): string {
  const first = sentenceSegmenter.segment(text)[Symbol.iterator]().next().value;
  return first?.segment.trim() || text;
}

const mutedComponents: MarkdownProps['components'] = {
  Paragraph: ({children}) => (
    <Text as="p" size="md" density="comfortable" variant="muted">
      {children}
    </Text>
  ),
};

interface SingleRunStopNoticeProps {
  stop: SingleRunStop;
}

export function SingleRunStopNotice({stop}: SingleRunStopNoticeProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const reason = stop.reason.trim();
  const headline = getFirstSentence(reason);
  const hasMore = headline !== reason;

  return (
    <Stack gap="sm" data-test-id="autofix-single-run-stop">
      <Flex align="center" gap="md">
        <Container flex="1">
          <Separator orientation="horizontal" />
        </Container>
        <Flex align="center" gap="xs">
          <IconSeer size="sm" variant="muted" />
          <Text size="sm" variant="muted" bold>
            {t('Seer stopped here')}
          </Text>
        </Flex>
        <Container flex="1">
          <Separator orientation="horizontal" />
        </Container>
      </Flex>
      <Stack gap="xs">
        <Markdown raw={`**${t('Next step:')}** ${stop.suggestion.trim()}`} />
        <Markdown raw={isExpanded ? reason : headline} components={mutedComponents} />
        {hasMore && (
          <Flex>
            <Button variant="link" size="xs" onClick={() => setIsExpanded(!isExpanded)}>
              {isExpanded ? t('Show less') : t('Show more')}
            </Button>
          </Flex>
        )}
      </Stack>
    </Stack>
  );
}
