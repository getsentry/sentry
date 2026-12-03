import {IconSeer} from '@sentry/icons/seer';

import {Container} from '@sentry/scraps/layout';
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
  const reason = stop.reason.trim();
  const suggestion = stop.suggestion.trim();
  const title = t('Next Step');
  const reasonLabel = t('Why did Seer stop here?');

  return (
    <Container data-test-id="autofix-single-run-stop">
      <ArtifactCard
        icon={<IconSeer />}
        title={title}
        onCopy={() =>
          copy(`# ${title}\n\n${suggestion}\n\n## ${reasonLabel}\n\n${reason}`, {
            successMessage: t('Copied to clipboard.'),
          })
        }
      >
        <ArtifactDetails gap="xs">
          <Markdown raw={suggestion} />
          <Markdown raw={getFirstSentence(reason)} components={mutedComponents} />
        </ArtifactDetails>
      </ArtifactCard>
    </Container>
  );
}
