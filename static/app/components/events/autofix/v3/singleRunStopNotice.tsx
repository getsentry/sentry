import {IconSeer} from '@sentry/icons/seer';

import {Container} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import type {SingleRunStop} from 'sentry/components/events/autofix/useExplorerAutofix';
import {SeerMarkdown} from 'sentry/components/seer/markdown';
import {t} from 'sentry/locale';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';

import {ArtifactCard} from './artifactCard';
import {ArtifactDetails} from './artifactDetails';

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
        <ArtifactDetails>
          <SeerMarkdown raw={suggestion} />
        </ArtifactDetails>
        <ArtifactDetails>
          <Text bold>{reasonLabel}</Text>
          <SeerMarkdown raw={reason} />
        </ArtifactDetails>
      </ArtifactCard>
    </Container>
  );
}
