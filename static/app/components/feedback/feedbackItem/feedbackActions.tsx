import {type CSSProperties, Fragment, useCallback} from 'react';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {trackAnalytics} from 'sentry/utils/analytics';
import type {FeedbackIssue} from 'sentry/utils/feedback/types';
import {useCopyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useOrganization} from 'sentry/utils/useOrganization';

import {FeedbackAssignedTo} from './feedbackAssignedTo';
import {useFeedbackActions} from './useFeedbackActions';

interface Props {
  compact: boolean;
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
  className?: string;
  style?: CSSProperties;
}

export function FeedbackActions({
  className,
  eventData,
  feedbackItem,
  compact,
  style,
}: Props) {
  const organization = useOrganization();
  const {copy} = useCopyToClipboard();
  const handleCopyToClipboard = useCallback(() => {
    const summary = feedbackItem.metadata.summary;
    const message =
      feedbackItem.metadata.message ?? feedbackItem.metadata.value ?? t('No message');
    const culprit = eventData?.culprit?.trim();
    const viewNames = eventData?.contexts?.app?.view_names?.filter(Boolean);

    const sourceLines = [];
    if (culprit) {
      sourceLines.push(`- ${culprit}`);
    }
    if (viewNames?.length) {
      sourceLines.push(t('- View names: %s', viewNames.join(', ')));
    }

    const markdown = [
      '# Feedback',
      '',
      ...(summary ? [`**Summary:** ${summary}`, ''] : []),
      '## Feedback Message',
      message,
      ...(sourceLines.length
        ? [
            '',
            '## Source (_where user was when feedback was sent_)',
            sourceLines.join('\n'),
          ]
        : []),
    ].join('\n');

    trackAnalytics('feedback.feedback-item-copy-as-markdown', {organization});

    copy(markdown, {
      successMessage: t('Copied feedback'),
      errorMessage: t('Failed to copy feedback'),
    });
  }, [copy, eventData, feedbackItem, organization]);
  const {enableDelete, onDelete, isResolved, onResolveClick, isSpam, onSpamClick} =
    useFeedbackActions({feedbackItem});

  if (!eventData) {
    return null;
  }

  const resolveLabel = isResolved ? t('Unresolve') : t('Resolve');
  const spamLabel = isSpam ? t('Move to Inbox') : t('Mark as Spam');

  const menuItems: MenuItemProps[] = [
    {key: 'resolve', label: resolveLabel, onAction: onResolveClick, hidden: !compact},
    {key: 'spam', label: spamLabel, onAction: onSpamClick, hidden: !compact},
    {key: 'copy', label: t('Copy as Markdown'), onAction: handleCopyToClipboard},
    {
      key: 'delete',
      priority: 'danger',
      label: t('Delete'),
      disabled: !enableDelete,
      onAction: onDelete,
      tooltip: enableDelete ? undefined : t('You must be an admin to delete feedback'),
    },
  ];

  return (
    <Flex gap="md" align="center" className={className} style={style}>
      <ErrorBoundary mini>
        <FeedbackAssignedTo
          feedbackIssue={feedbackItem as unknown as Group}
          feedbackEvent={eventData}
        />
      </ErrorBoundary>
      {!compact && (
        <Fragment>
          <Button
            size="xs"
            variant={isResolved ? 'secondary' : 'primary'}
            onClick={onResolveClick}
          >
            {resolveLabel}
          </Button>
          <Button size="xs" variant="secondary" onClick={onSpamClick}>
            {spamLabel}
          </Button>
        </Fragment>
      )}
      <DropdownMenu
        position="bottom-end"
        trigger={triggerProps => (
          <OverlayTrigger.IconButton
            {...triggerProps}
            aria-label={t('More feedback actions')}
            icon={<IconEllipsis />}
            size="xs"
          />
        )}
        items={menuItems}
      />
    </Flex>
  );
}
