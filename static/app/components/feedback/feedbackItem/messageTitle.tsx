import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Flex} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';

import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';

import {FeedbackItemUsername} from './feedbackItemUsername';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
}

export function MessageTitle({feedbackItem, eventData}: Props) {
  const isSpam = eventData?.occurrence?.evidenceData.isSpam;

  return (
    <Flex align="baseline" gap="md" minHeight="24px" minWidth={0}>
      <FeedbackItemUsername feedbackIssue={feedbackItem} />
      {isSpam ? (
        <Tag variant="danger">
          <InfoText
            variant="inherit"
            position="left"
            title={tct(
              'This feedback was automatically marked as spam. Learn more by [link:reading our docs.]',
              {
                link: (
                  <ExternalLink href="https://docs.sentry.io/product/user-feedback/#spam-detection-for-user-feedback" />
                ),
              }
            )}
          >
            {t('spam')}
          </InfoText>
        </Tag>
      ) : null}
    </Flex>
  );
}
