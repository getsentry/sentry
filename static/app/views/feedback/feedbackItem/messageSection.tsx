import styled from '@emotion/styled';

import {CopyToClipboardButton} from '@sentry/scraps/clipboard';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {RevealOnHover} from '@sentry/scraps/revealOnHover';
import {Text} from '@sentry/scraps/text';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ScreenshotSection} from './screenshotSection';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
}

export function MessageSection({eventData, feedbackItem}: Props) {
  const organization = useOrganization();
  const canReadAttachments = hasEveryAccess(['attachment:read'], {organization});
  const project = feedbackItem.project;
  const {message} = feedbackItem.metadata;

  return (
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
            <Text as="p" size="md" density="comfortable" wrap="pre-wrap" trim={false}>
              {message}
            </Text>
          </FeedbackQuote>
          <RevealOnHover.Action>
            <Text size="md" density="comfortable">
              <Flex as="span" align="center" height="1lh">
                <CopyToClipboardButton
                  aria-label={t('Copy feedback message')}
                  size="zero"
                  text={message}
                  tooltipProps={{title: t('Copy feedback message')}}
                  variant="transparent"
                />
              </Flex>
            </Text>
          </RevealOnHover.Action>
        </RevealOnHover>
      )}
      {eventData && project && canReadAttachments ? (
        <ScreenshotSection
          event={eventData}
          organization={organization}
          projectSlug={project.slug}
        />
      ) : null}
    </Stack>
  );
}

const FeedbackQuote = styled(Container)`
  border-inline-start: 2px solid ${p => p.theme.tokens.border.primary};
  padding-inline-start: ${p => p.theme.space.lg};
  overflow-wrap: anywhere;
`;
