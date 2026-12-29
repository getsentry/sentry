import {useState} from 'react';
import {IconPause} from '@sentry/icons/pause';

import {Button} from '@sentry/scraps/button';
import {Container, Flex} from '@sentry/scraps/layout';
import {Markdown, type MarkdownProps} from '@sentry/scraps/markdown';
import {Text} from '@sentry/scraps/text';

import type {SingleRunStop} from 'sentry/components/events/autofix/useExplorerAutofix';
import {t} from 'sentry/locale';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';

import {ArtifactCard} from './artifactCard';
import {ArtifactDetails} from './artifactDetails';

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
  const {copy} = useCopyToClipboard();
  const [isExpanded, setIsExpanded] = useState(false);
  const reason = stop.reason.trim();
  const suggestion = stop.suggestion.trim();
  const headline = getFirstSentence(reason);
  const hasMore = headline !== reason;
  const title = t('Seer stopped early');
  const nextStep = `**${t('Next step:')}** ${suggestion}`;

  return (
    <Container data-test-id="autofix-single-run-stop">
      <ArtifactCard
        icon={
          <Flex
            align="center"
            justify="center"
            padding="xs"
            radius="full"
            background="transparent.danger.muted"
          >
            <IconPause size="xs" variant="danger" />
          </Flex>
        }
        title={title}
        onCopy={() =>
          copy(`# ${title}\n\n${nextStep}\n\n${reason}`, {
            successMessage: t('Copied to clipboard.'),
          })
        }
      >
        <ArtifactDetails gap="xs">
          <Markdown raw={nextStep} />
          <Markdown raw={isExpanded ? reason : headline} components={mutedComponents} />
          {hasMore && (
            <Flex>
              <Button variant="link" size="xs" onClick={() => setIsExpanded(!isExpanded)}>
                {isExpanded ? t('Show less') : t('Show more')}
              </Button>
            </Flex>
          )}
        </ArtifactDetails>
      </ArtifactCard>
    </Container>
  );
}
