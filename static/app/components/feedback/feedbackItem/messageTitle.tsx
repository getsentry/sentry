import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {Separator} from '@sentry/scraps/separator';
import {Heading, Text} from '@sentry/scraps/text';

import {AiPrivacyTooltip} from 'sentry/components/aiPrivacyTooltip';
import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {TimeSince} from 'sentry/components/timeSince';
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

  const {summary} = feedbackItem.metadata;
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();

  return (
    <Stack as="header" gap="sm">
      {areAiFeaturesAllowed && summary ? (
        <Heading as="h2" size="xl" wordBreak="break-word">
          <AiPrivacyTooltip>{summary}</AiPrivacyTooltip>
        </Heading>
      ) : null}
      <Flex align="baseline" gap="md" minWidth={0}>
        <Flex align="center" flexShrink={0} gap="md">
          <Text size="sm" variant="muted" wrap="nowrap">
            {textProps => (
              <TimeSince
                {...textProps}
                date={feedbackItem.firstSeen}
                tooltipPrefix={t('Submitted')}
                tooltipShowSeconds
              />
            )}
          </Text>
          <Container display="flex" height="12px">
            <Separator orientation="vertical" borderColor="secondary" aria-hidden />
          </Container>
        </Flex>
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
                      <ExternalLink href="https://docs.sentry.io/product/user-feedback/#spam-detection-for-feedback" />
                    ),
                  }
                )}
              >
                {t('spam')}
              </InfoText>
            </Tag>
          ) : null}
        </Flex>
      </Flex>
    </Stack>
  );
}
