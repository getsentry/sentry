import {useState} from 'react';
import styled from '@emotion/styled';
import {IconEllipsis} from '@sentry/icons/ellipsis';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tooltip} from '@sentry/scraps/tooltip';

import {Card} from 'sentry/components/card';
import {ImageVisualization} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/imageVisualization';
import {LazyScreenshotModal} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/lazyScreenshotModal';
import {modalCss} from 'sentry/components/events/eventTagsAndScreenshot/screenshot/modalCss';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LazyRender} from 'sentry/components/lazyRender';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {t} from 'sentry/locale';
import type {IssueAttachment} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {resolveHostname} from 'sentry/utils/api/resolveHostname';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';

type Props = {
  attachments: IssueAttachment[];
  eventAttachment: IssueAttachment;
  eventId: string;
  groupId: string;
  onDelete: (attachment: IssueAttachment) => void;
  projectSlug: Project['slug'];
};

export function ScreenshotCard({
  eventAttachment,
  attachments,
  groupId,
  projectSlug,
  eventId,
  onDelete,
}: Props) {
  const {openModal} = useModal();

  const organization = useOrganization();
  const [loadingImage, setLoadingImage] = useState(true);

  const downloadUrl = resolveHostname(
    `/api/0/projects/${organization.slug}/${projectSlug}/events/${eventId}/attachments/${eventAttachment.id}/?download=1`
  );

  function handleDelete() {
    trackAnalytics('issue_details.attachment_tab.screenshot_modal_deleted', {
      organization,
    });
    onDelete(eventAttachment);
  }

  function openVisualizationModal() {
    trackAnalytics('issue_details.attachment_tab.screenshot_modal_opened', {
      organization,
    });
    openModal(
      modalProps => (
        <LazyLoad
          LazyComponent={LazyScreenshotModal}
          {...modalProps}
          projectSlug={projectSlug}
          groupId={groupId}
          eventAttachment={eventAttachment}
          downloadUrl={downloadUrl}
          onDelete={handleDelete}
          attachments={attachments}
          onDownload={() =>
            trackAnalytics('issue_details.attachment_tab.screenshot_modal_download', {
              organization,
            })
          }
        />
      ),
      {modalCss}
    );
  }

  return (
    <StyledCard>
      <Flex justify="between" flexShrink={0} paddingBottom="md">
        <Stack minWidth="0">
          <Tooltip title={eventAttachment.name} showOnlyOnOverflow skipWrapper>
            <AttachmentName>{eventAttachment.name}</AttachmentName>
          </Tooltip>
          <div>
            <DateTime date={eventAttachment.dateCreated} /> &middot;{' '}
            <Link
              to={`/organizations/${organization.slug}/issues/${groupId}/events/${eventAttachment.event_id}/`}
            >
              <Tooltip skipWrapper title={t('View Event')}>
                {getShortEventId(eventAttachment.event_id)}
              </Tooltip>
            </Link>
          </div>
        </Stack>
        <DropdownMenu
          items={[
            {
              key: 'download',
              label: t('Download'),
              onAction: () => {
                window.open(downloadUrl, '_blank');
              },
            },
            {
              key: 'delete',
              label: t('Delete'),
              onAction: () => {
                openConfirmModal({
                  onConfirm: () => onDelete(eventAttachment),
                  message: <h6>{t('Are you sure you want to delete this image?')}</h6>,
                  priority: 'danger',
                  confirmText: t('Delete'),
                });
              },
              priority: 'danger',
            },
          ]}
          position="bottom-end"
          trigger={triggerProps => (
            <OverlayTrigger.IconButton
              {...triggerProps}
              aria-label={t('Actions')}
              size="xs"
              variant="transparent"
              icon={<IconEllipsis direction="down" size="sm" />}
            />
          )}
        />
      </Flex>
      <CardBody>
        <StyledPanelBody
          onClick={() => openVisualizationModal()}
          data-test-id={`screenshot-${eventAttachment.id}`}
        >
          <LazyRender containerHeight={250} withoutContainer>
            <StyledImageVisualization
              attachment={eventAttachment}
              orgSlug={organization.slug}
              projectSlug={projectSlug}
              eventId={eventId}
              onLoad={() => setLoadingImage(false)}
              onError={() => setLoadingImage(false)}
            />
            {loadingImage && (
              <Flex align="center" justify="center" position="absolute" inset="0">
                <LoadingIndicator mini />
              </Flex>
            )}
          </LazyRender>
        </StyledPanelBody>
      </CardBody>
    </StyledCard>
  );
}

const StyledCard = styled(Card)`
  margin: 0;
  padding: ${p => p.theme.space.md} ${p => p.theme.space.lg};
`;

const AttachmentName = styled('span')`
  font-weight: ${p => p.theme.font.weight.sans.medium};
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;

const CardBody = styled('div')`
  max-height: 250px;
  min-height: 250px;
  overflow: hidden;
  border-bottom: 1px solid ${p => p.theme.colors.gray100};
`;

const StyledPanelBody = styled(PanelBody)`
  height: 100%;
  min-height: 48px;
  overflow: hidden;
  cursor: pointer;
  position: relative;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1;
  border-radius: ${p => p.theme.radius.md};
`;

const StyledImageVisualization = styled(ImageVisualization)`
  height: 100%;
  object-fit: contain;
  border: 0;
`;
