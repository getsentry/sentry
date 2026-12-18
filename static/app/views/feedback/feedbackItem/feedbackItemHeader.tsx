import {IconArrow} from '@sentry/icons/arrow';

import {Button} from '@sentry/scraps/button';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {useDimensions} from '@sentry/scraps/useDimensions';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {ExternalIssueList} from 'sentry/components/group/externalIssuesList';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';

import {FeedbackActions} from './feedbackActions';
import {FeedbackShortId} from './feedbackShortId';
import {FeedbackViewers} from './feedbackViewers';

interface Props {
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
  onBackToList: () => void;
}

export function FeedbackItemHeader({eventData, feedbackItem, onBackToList}: Props) {
  const {ref: wrapperRef, width} = useDimensions();

  return (
    <Stack gap="md" padding="md xl" borderBottomColor="secondary" ref={wrapperRef}>
      <Flex wrap="wrap" flex="1 1 auto" gap="md" justify="between" align="center">
        <Flex gap="md" align="center">
          <Container display={{zero: 'block', '3xl': 'none'}}>
            <Button
              variant="primary"
              icon={<IconArrow direction="left" size="xs" />}
              onClick={onBackToList}
              size="zero"
              aria-label={t('Back to list')}
            />
          </Container>
          <FeedbackShortId feedbackItem={feedbackItem} />
        </Flex>
        <FeedbackActions
          eventData={eventData}
          feedbackItem={feedbackItem}
          compact={width < 480}
          style={{lineHeight: 1}}
        />
      </Flex>

      {eventData && feedbackItem.project ? (
        <ErrorBoundary mini>
          <Flex wrap="wrap" justify="between" align="center" gap="md">
            <Flex direction="row" gap="md" flex="1 1 auto">
              <ExternalIssueList
                group={feedbackItem as unknown as Group}
                event={eventData}
              />
            </Flex>
            {feedbackItem.seenBy.length ? (
              <Flex justify="end">
                <Flex gap="md" align="center">
                  <Text variant="muted" size="sm">
                    {t('Seen by')}
                  </Text>
                  <FeedbackViewers feedbackItem={feedbackItem} />
                </Flex>
              </Flex>
            ) : null}
          </Flex>
        </ErrorBoundary>
      ) : null}
    </Stack>
  );
}
