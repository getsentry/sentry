import {IconArrow} from '@sentry/icons/arrow';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {useGroupExternalIssues} from 'sentry/components/group/externalIssuesList/hooks/useGroupExternalIssues';
import {LinkedIssueRows} from 'sentry/components/group/externalIssuesList/linkedIssueRows';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {useDimensions, type Dimensions} from 'sentry/utils/useDimensions';

import {FeedbackActions} from './feedbackActions';
import {FeedbackShortId} from './feedbackShortId';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
  onBackToList?: () => void;
}

function dimensionsToSize({width}: Dimensions) {
  return width < 480 ? 'small' : 'large';
}

export function FeedbackItemHeader({eventData, feedbackItem, onBackToList}: Props) {
  const {ref: wrapperRef, ...dimensions} = useDimensions();

  return (
    <Stack gap="md" padding="md xl" borderBottomColor="secondary" ref={wrapperRef}>
      <Flex wrap="wrap" flex="1 1 auto" gap="md" justify="between" align="center">
        <Flex gap="md" align="center">
          {onBackToList && (
            <Container display={{zero: 'block', '3xl': 'none'}}>
              <Button
                variant="primary"
                icon={<IconArrow direction="left" size="xs" />}
                onClick={onBackToList}
                size="zero"
                aria-label={t('Back to list')}
              />
            </Container>
          )}
          <FeedbackShortId feedbackItem={feedbackItem} />
        </Flex>
        <FeedbackActions
          eventData={eventData}
          feedbackItem={feedbackItem}
          size={dimensionsToSize(dimensions)}
          style={{lineHeight: 1}}
        />
      </Flex>

      {eventData && feedbackItem.project ? (
        <ErrorBoundary mini>
          <FeedbackLinkedIssues eventData={eventData} feedbackItem={feedbackItem} />
        </ErrorBoundary>
      ) : null}
    </Stack>
  );
}

function FeedbackLinkedIssues({
  eventData,
  feedbackItem,
}: {
  eventData: Event;
  feedbackItem: FeedbackIssue;
}) {
  const {linkedIssues} = useGroupExternalIssues({
    group: feedbackItem as unknown as Group,
    event: eventData,
  });

  if (linkedIssues.length === 0) {
    return null;
  }

  // One bordered item per issue, sized to its content, so they sit side by
  // side instead of stretching across the header.
  return (
    <Flex wrap="wrap" gap="md">
      {linkedIssues.map(linkedIssue => (
        <Container key={linkedIssue.key} width="max-content" maxWidth="100%">
          <LinkedIssueRows linkedIssues={[linkedIssue]} />
        </Container>
      ))}
    </Flex>
  );
}
