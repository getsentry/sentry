import {IconImage} from '@sentry/icons/image';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {Flex, Grid} from '@sentry/scraps/layout';
import {useModal} from '@sentry/scraps/modal';
import {Text} from '@sentry/scraps/text';

import {
  useDeleteEventAttachmentOptimistic,
  useFetchEventAttachments,
} from 'sentry/actionCreators/events';
import {hasEveryAccess} from 'sentry/components/acl/access';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {EventAttachment} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import {useProjectFromSlug} from 'sentry/utils/useProjectFromSlug';

import {DelayedLoading} from './delayedLoading';
import {FeedbackScreenshot} from './feedbackScreenshot';
import {modalCss, ScreenshotsModal} from './screenshotsModal';

type Props = {event: Event; organization: Organization; projectSlug: string};

export function ScreenshotSection({event, organization, projectSlug}: Props) {
  const {openModal} = useModal();
  const {
    data: screenshots,
    isLoading,
    isError,
    refetch,
  } = useFetchEventAttachments({
    orgSlug: organization.slug,
    projectSlug,
    eventId: event.id,
  });
  const {mutate: deleteAttachment} = useDeleteEventAttachmentOptimistic();
  const project = useProjectFromSlug({organization, projectSlug});
  // Team admins hold attachment:write through their team role, so check the project too.
  const canDelete =
    hasEveryAccess(['attachment:read'], {organization}) &&
    hasEveryAccess(['attachment:write'], {organization, project});

  function confirmDelete(screenshot: EventAttachment) {
    openConfirmModal({
      title: t('Delete screenshot?'),
      message: t(
        '%s will be permanently deleted. This action cannot be undone.',
        screenshot.name
      ),
      confirmText: t('Delete screenshot'),
      onConfirm: () =>
        deleteAttachment({
          orgSlug: organization.slug,
          projectSlug,
          eventId: screenshot.event_id,
          attachmentId: screenshot.id,
        }),
      priority: 'danger',
    });
  }

  if (isLoading) {
    // Most reports have no attachments, so this usually resolves to nothing.
    return (
      <DelayedLoading>
        <Flex role="status" align="center" gap="sm">
          <IconImage variant="muted" size="sm" />
          <Text size="sm" variant="muted">
            {t('Loading attachments…')}
          </Text>
        </Flex>
      </DelayedLoading>
    );
  }

  if (isError && !screenshots) {
    return (
      <Flex align="center" gap="md" wrap="wrap">
        <Text size="sm" variant="muted">
          {t('Could not load attachments')}
        </Text>
        <Button size="xs" onClick={() => refetch()}>
          {t('Try again')}
        </Button>
      </Flex>
    );
  }

  if (!screenshots?.length) {
    return null;
  }

  return (
    <Grid
      role="list"
      aria-label={t('Attachments')}
      columns="repeat(auto-fit, minmax(min(100%, 216px), 1fr))"
      gap="md"
      maxWidth={screenshots.length === 1 ? '480px' : '960px'}
    >
      {screenshots.map((screenshot, index) => (
        <FeedbackScreenshot
          key={screenshot.id}
          orgSlug={organization.slug}
          projectSlug={projectSlug}
          attachment={screenshot}
          eventId={screenshot.event_id}
          onOpen={() => {
            openModal(
              modalProps => (
                <ScreenshotsModal
                  {...modalProps}
                  organization={organization}
                  projectSlug={projectSlug}
                  screenshots={screenshots}
                  initialIndex={index}
                />
              ),
              {modalCss}
            );
          }}
          onDelete={canDelete ? () => confirmDelete(screenshot) : undefined}
        />
      ))}
    </Grid>
  );
}
