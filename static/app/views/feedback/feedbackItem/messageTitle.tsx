import {Fragment} from 'react';

import {Tag} from '@sentry/scraps/badge';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {ExternalLink} from '@sentry/scraps/link';
import {RelativeTime, RELATIVE_TIME_MAX_WIDTH} from '@sentry/scraps/relativeTime';
import {Separator} from '@sentry/scraps/separator';
import {Heading, Text} from '@sentry/scraps/text';

import {AiPrivacyTooltip} from 'sentry/components/aiPrivacyTooltip';
import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import {GroupActivityType, GroupStatus} from 'sentry/types/group';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';

import {FeedbackItemUsername} from './feedbackItemUsername';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
}

export function MessageTitle({feedbackItem, eventData}: Props) {
  const isSpam = eventData?.occurrence?.evidenceData.isSpam;

  const resolvedAt =
    feedbackItem.status === GroupStatus.RESOLVED
      ? feedbackItem.activity.find(
          activity => activity.type === GroupActivityType.SET_RESOLVED
        )?.dateCreated
      : undefined;
  const {summary} = feedbackItem.metadata;
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();

  return (
    <Stack as="header" gap="sm">
      {areAiFeaturesAllowed && summary ? (
        <Container containerType="inline-size">
          <Heading
            as="h2"
            size={{zero: 'lg', lg: 'xl'}}
            wordBreak="break-word"
            textWrap="balance"
          >
            <Flex as="span">
              <AiPrivacyTooltip>{summary}</AiPrivacyTooltip>
            </Flex>
          </Heading>
        </Container>
      ) : null}
      <Flex align="baseline" gap="md" minWidth={0}>
        <Flex align="center" flexShrink={0} gap="md">
          <Text size="sm" variant="muted" wrap="nowrap">
            {textProps => (
              <TimeSince
                {...textProps}
                date={feedbackItem.firstSeen}
                maxWidth={RELATIVE_TIME_MAX_WIDTH}
                tooltipBody={
                  <Fragment>
                    <RelativeTime
                      date={feedbackItem.firstSeen}
                      label={t('Submitted')}
                      showSeconds
                    />
                    {resolvedAt && (
                      <RelativeTime date={resolvedAt} label={t('Resolved')} showSeconds />
                    )}
                  </Fragment>
                }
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
                aria-label={t('Spam detection')}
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
