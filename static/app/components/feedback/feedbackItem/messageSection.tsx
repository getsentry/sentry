import styled from '@emotion/styled';

import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Separator} from '@sentry/scraps/separator';
import {Heading, Text} from '@sentry/scraps/text';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {AiPrivacyTooltip} from 'sentry/components/aiPrivacyTooltip';
import {useOrganizationSeerSetup} from 'sentry/components/events/autofix/useOrganizationSeerSetup';
import {TimeSince} from 'sentry/components/timeSince';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {FeedbackItemSection} from './feedbackItemSection';
import {MessageTitle} from './messageTitle';
import {ScreenshotSection} from './screenshotSection';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
}

export function MessageSection({eventData, feedbackItem}: Props) {
  const organization = useOrganization();
  const hasRole = hasEveryAccess(['attachment:read'], {organization});
  const project = feedbackItem.project;
  const {message, summary} = feedbackItem.metadata;

  return (
    <FeedbackItemSection sectionKey="message">
      <Stack as="header" gap="sm">
        {summary ? <FeedbackSummary summary={summary} /> : null}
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
          <MessageTitle eventData={eventData} feedbackItem={feedbackItem} />
        </Flex>
      </Stack>
      <Stack gap="lg" paddingTop="md">
        {message.trim() && (
          <RevealOnHover align="start" gap="sm" maxWidth="100%" width="fit-content">
            <FeedbackQuote
              as="blockquote"
              aria-label={t('Submitted feedback')}
              margin="0"
              maxWidth="74ch"
              minWidth={0}
            >
              <Text as="p" size="md" density="comfortable" wrap="pre-wrap">
                {message}
              </Text>
            </FeedbackQuote>
            <RevealOnHover.Action>
              <CopyToClipboardButton
                aria-label={t('Copy feedback message')}
                size="zero"
                text={message}
                tooltipProps={{title: t('Copy feedback message')}}
                variant="transparent"
              />
            </RevealOnHover.Action>
          </RevealOnHover>
        )}
        {eventData && project && hasRole ? (
          <ScreenshotSection
            event={eventData}
            organization={organization}
            projectSlug={project.slug}
          />
        ) : null}
      </Stack>
    </FeedbackItemSection>
  );
}

function FeedbackSummary({summary}: {summary: string}) {
  const {areAiFeaturesAllowed} = useOrganizationSeerSetup();

  return areAiFeaturesAllowed ? (
    <Heading as="h2" size="xl" wordBreak="break-word">
      <AiPrivacyTooltip>{summary}</AiPrivacyTooltip>
    </Heading>
  ) : null;
}

const FeedbackQuote = styled(Container)`
  border-inline-start: 2px solid ${p => p.theme.tokens.border.primary};
  padding-inline-start: ${p => p.theme.space.lg};
  overflow-wrap: anywhere;
`;
