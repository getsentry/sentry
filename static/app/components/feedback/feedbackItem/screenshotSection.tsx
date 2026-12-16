import styled from '@emotion/styled';
import {IconDelete} from '@sentry/icons/delete';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {useModal} from '@sentry/scraps/modal/store';

import {useDeleteEventAttachmentOptimistic} from 'sentry/actionCreators/events';
import {hasEveryAccess} from 'sentry/components/acl/access';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import {useProjectFromSlug} from 'sentry/utils/useProjectFromSlug';

import {FeedbackScreenshot} from './feedbackScreenshot';
import {modalCss, ScreenshotsModal} from './screenshotsModal';
import {useFeedbackScreenshot} from './useFeedbackHasScreenshot';

type Props = {event: Event; organization: Organization; projectSlug: string};

export function ScreenshotSection({event, organization, projectSlug}: Props) {
  const {openModal} = useModal();

  const {screenshots} = useFeedbackScreenshot({projectSlug, event});
  const {mutate: deleteAttachment} = useDeleteEventAttachmentOptimistic();
  const project = useProjectFromSlug({organization, projectSlug});
  // Team admins hold attachment:write through their team role, so check the project too.
  const canDelete =
    hasEveryAccess(['attachment:read'], {organization}) &&
    hasEveryAccess(['attachment:write'], {organization, project});

  return screenshots.length ? (
    <ScreenshotWrapper>
      {screenshots.map(screenshot => (
        <li key={screenshot.id}>
          <FixedSizeFeedbackScreenshot
            organization={organization}
            projectSlug={projectSlug}
            screenshot={screenshot}
            onClick={() => {
              openModal(
                modalProps => (
                  <ScreenshotsModal
                    {...modalProps}
                    organization={organization}
                    projectSlug={projectSlug}
                    screenshots={screenshots}
                    initialIndex={screenshots.indexOf(screenshot)}
                  />
                ),
                {modalCss}
              );
            }}
          />
          {canDelete ? (
            <Button
              icon={<IconDelete />}
              variant="transparent"
              size="xs"
              onClick={() => {
                openConfirmModal({
                  header: t('Delete screenshot?'),
                  message: t('This action cannot be undone.'),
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
              }}
              aria-label={t('Delete screenshot')}
            />
          ) : null}
        </li>
      ))}
    </ScreenshotWrapper>
  ) : null;
}

const ScreenshotWrapper = styled('ul')`
  display: flex;
  flex-wrap: wrap;
  gap: ${p => p.theme.space.lg};
  margin: 0;
  padding: 0;
  list-style: none;

  & > li {
    display: flex;
    gap: ${p => p.theme.space.md};
  }
`;

const FixedSizeFeedbackScreenshot = styled(FeedbackScreenshot)`
  max-width: 360px;
  max-height: 360px;
`;
