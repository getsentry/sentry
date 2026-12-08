import type {CSSProperties} from 'react';
import {useCallback} from 'react';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {useGroupExternalIssues} from 'sentry/components/group/externalIssuesList/hooks/useGroupExternalIssues';
import {IssueTrackerActionDropdown} from 'sentry/components/group/externalIssuesList/issueTrackerActions';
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
  eventData: Event | undefined;
  feedbackItem: FeedbackIssue;
  size: 'small' | 'large';
  className?: string;
  style?: CSSProperties;
}

export function FeedbackActions({
  className,
  eventData,
  feedbackItem,
  size,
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
  const {integrations, linkedIssues, isLoading} = useGroupExternalIssues({
    group: feedbackItem as unknown as Group,
    event: eventData,
  });

  const {enableDelete, onDelete, isResolved, onResolveClick, isSpam, onSpamClick} =
    useFeedbackActions({feedbackItem});

  if (!eventData) {
    return null;
  }

  const showResolveButton = size === 'large';

  const menuItems: MenuItemProps[] = [
    {
      key: 'resolve',
      label: isResolved ? t('Unresolve') : t('Resolve'),
      onAction: onResolveClick,
      hidden: showResolveButton,
    },
    {key: 'copy', label: t('Copy as Markdown'), onAction: handleCopyToClipboard},
    {
      key: 'spam',
      label: isSpam ? t('Move to Inbox') : t('Mark as Spam'),
      onAction: onSpamClick,
    },
    {
      key: 'setup-issue-tracking',
      label: t('Set Up Issue Tracking'),
      hidden: isLoading || integrations.length > 0 || linkedIssues.length > 0,
      to: `/settings/${organization.slug}/integrations/?category=issue%20tracking`,
    },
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
        <IssueTrackerActionDropdown integrations={integrations} isLoading={isLoading} />
      </ErrorBoundary>
      <ErrorBoundary mini>
        <FeedbackAssignedTo
          feedbackIssue={feedbackItem as any as Group}
          feedbackEvent={eventData}
        />
      </ErrorBoundary>
      {showResolveButton ? (
        <Button
          size="xs"
          variant={isResolved ? 'secondary' : 'primary'}
          onClick={onResolveClick}
        >
          {isResolved ? t('Unresolve') : t('Resolve')}
        </Button>
      ) : null}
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
