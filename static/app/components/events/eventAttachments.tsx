import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {LinkButton} from '@sentry/scraps/button';
import {Flex} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {
  useDeleteEventAttachmentOptimistic,
  useFetchEventAttachments,
} from 'sentry/actionCreators/events';
import {FileSize} from 'sentry/components/fileSize';
import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {LoadingError} from 'sentry/components/loadingError';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group, IssueAttachment} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {InlineEventAttachment} from 'sentry/views/issueDetails/groupEventAttachments/inlineEventAttachment';
import {Tab, TabPaths} from 'sentry/views/issueDetails/types';
import {useGroupDetailsRoute} from 'sentry/views/issueDetails/useGroupDetailsRoute';

import {EventAttachmentActions} from './eventAttachmentActions';
import {EventAttachmentsCrashReportsNotice} from './eventAttachmentsCrashReportsNotice';
import {
  EventAttachmentsQuotaExceededNotice,
  hasAttachmentsQuotaExceeded,
} from './eventAttachmentsQuotaExceededNotice';

const ATTACHMENT_COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: '1fr'},
  {key: 'size', width: 'auto'},
  {key: 'actions', width: 'auto'},
];

type EventAttachmentsProps = {
  event: Event;
  /**
   * Group is not available everywhere this component is used
   */
  group: Group | undefined;
  project: Project;
  disableCollapsePersistence?: boolean;
};

type AttachmentPreviewOpenMap = Record<string, boolean>;

const attachmentPreviewIsOpen = (
  attachmentPreviews: Record<string, boolean>,
  attachment: IssueAttachment
) => {
  return attachmentPreviews[attachment.id] === true;
};

function ViewAllGroupAttachmentsButton() {
  const {baseUrl} = useGroupDetailsRoute();
  const location = useLocation();

  return (
    <LinkButton
      size="xs"
      to={{pathname: `${baseUrl}${TabPaths[Tab.ATTACHMENTS]}`, query: location.query}}
    >
      {t('View All Attachments')}
    </LinkButton>
  );
}

function EventAttachmentsContent({
  event,
  project,
  group,
  disableCollapsePersistence,
}: EventAttachmentsProps) {
  const organization = useOrganization();
  const {
    data: attachments = [],
    isPending,
    isError,
    refetch,
  } = useFetchEventAttachments({
    orgSlug: organization.slug,
    projectSlug: project.slug,
    eventId: event.id,
  });
  const {mutate: deleteAttachment} = useDeleteEventAttachmentOptimistic();
  const [attachmentPreviews, setAttachmentPreviews] = useState<AttachmentPreviewOpenMap>(
    {}
  );
  const crashFileStripped = event.metadata.stripped_crash;
  // Wait for the stored attachments so we know whether some or all of them were dropped
  const attachmentsQuotaExceeded =
    !isPending &&
    organization.features.includes('attachments-quota-exceeded-notice') &&
    hasAttachmentsQuotaExceeded(event);

  if (isError) {
    return (
      <FoldSection sectionKey={SectionKey.ATTACHMENTS} title={t('Attachments')}>
        <LoadingError
          onRetry={refetch}
          message={t('An error occurred while fetching attachments')}
        />
      </FoldSection>
    );
  }

  if (!attachments.length && !crashFileStripped && !attachmentsQuotaExceeded) {
    return null;
  }

  const title = t('Attachments (%s)', attachments.length);

  const togglePreview = (attachment: IssueAttachment) => {
    setAttachmentPreviews(previewsMap => ({
      ...previewsMap,
      [attachment.id]: !previewsMap[attachment.id],
    }));
  };

  return (
    <FoldSection
      sectionKey={SectionKey.ATTACHMENTS}
      title={title}
      actions={project && group ? <ViewAllGroupAttachmentsButton /> : null}
      disableCollapsePersistence={disableCollapsePersistence}
    >
      {crashFileStripped && (
        <EventAttachmentsCrashReportsNotice
          orgSlug={organization.slug}
          projectSlug={project.slug}
          groupId={event.groupID!}
        />
      )}

      {attachmentsQuotaExceeded && (
        <EventAttachmentsQuotaExceededNotice
          project={project}
          variant={attachments.length > 0 ? 'some' : 'all'}
        />
      )}

      {attachments.length > 0 && (
        <Table
          columns={ATTACHMENT_COLUMNS}
          header={
            <Table.HeaderRow>
              <Table.HeaderCell>
                <Name>{t('File Name')}</Name>
              </Table.HeaderCell>
              <Table.HeaderCell>
                <Flex align="center" justify="end" whiteSpace="nowrap">
                  {t('Size')}
                </Flex>
              </Table.HeaderCell>
              <Table.HeaderCell>{t('Actions')}</Table.HeaderCell>
            </Table.HeaderRow>
          }
        >
          {attachments.map(attachment => (
            <Fragment key={attachment.id}>
              <Table.Row>
                <Table.RowCell>
                  <Name>{attachment.name}</Name>
                </Table.RowCell>

                <Table.RowCell>
                  <Flex align="center" justify="end" whiteSpace="nowrap">
                    <FileSize bytes={attachment.size} />
                  </Flex>
                </Table.RowCell>
                <Table.RowCell>
                  <EventAttachmentActions
                    withPreviewButton
                    attachment={attachment}
                    projectSlug={project.slug}
                    onDelete={() =>
                      deleteAttachment({
                        orgSlug: organization.slug,
                        projectSlug: project.slug,
                        eventId: event.id,
                        attachmentId: attachment.id,
                      })
                    }
                    onPreviewClick={() => togglePreview(attachment)}
                    previewIsOpen={attachmentPreviewIsOpen(
                      attachmentPreviews,
                      attachment
                    )}
                  />
                </Table.RowCell>
              </Table.Row>
              {attachmentPreviewIsOpen(attachmentPreviews, attachment) ? (
                <Table.FullWidthRow>
                  <InlineEventAttachment
                    attachment={attachment}
                    eventId={event.id}
                    projectSlug={project.slug}
                  />
                </Table.FullWidthRow>
              ) : null}
            </Fragment>
          ))}
        </Table>
      )}
    </FoldSection>
  );
}

export function EventAttachments(props: EventAttachmentsProps) {
  const organization = useOrganization();

  if (!organization.features.includes('event-attachments')) {
    return null;
  }

  return <EventAttachmentsContent {...props} />;
}

const Name = styled('div')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
`;
