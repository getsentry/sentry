import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Tooltip} from '@sentry/scraps/tooltip';

import {EventAttachmentActions} from 'sentry/components/events/eventAttachmentActions';
import {FileSize} from 'sentry/components/fileSize';
import {t} from 'sentry/locale';
import type {IssueAttachment} from 'sentry/types/group';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';

import {InlineEventAttachment} from './inlineEventAttachment';

const friendlyAttachmentType: Record<string, string> = {
  'event.minidump': t('Minidump'),
  'event.applecrashreport': t('Apple Crash Report'),
  'playstation.prosperodump': t('Prosperodump'),
  'event.attachment': t('Other'),
};

type Props = {
  attachment: IssueAttachment;
  groupId: string;
  onDelete: (attachment: IssueAttachment) => void;
  projectSlug: string;
};

export function GroupEventAttachmentsTableRow({
  attachment,
  projectSlug,
  onDelete,
  groupId,
}: Props) {
  const organization = useOrganization();
  const [previewIsOpen, setPreviewIsOpen] = useState(false);

  const handlePreviewClick = () => {
    setPreviewIsOpen(!previewIsOpen);
  };

  const sharedClassName = previewIsOpen ? 'preview-open' : undefined;

  return (
    <Fragment>
      <Table.Row className={sharedClassName}>
        <Table.RowCell className={sharedClassName} whiteSpace="nowrap">
          <div>
            <AttachmentName>{attachment.name}</AttachmentName>
            <div>
              <DateTime date={attachment.dateCreated} /> &middot;{' '}
              <Link
                to={`/organizations/${organization.slug}/issues/${groupId}/events/${attachment.event_id}/`}
              >
                <Tooltip skipWrapper title={t('View Event')}>
                  {getShortEventId(attachment.event_id)}
                </Tooltip>
              </Link>
            </div>
          </div>
        </Table.RowCell>
        <Table.RowCell className={sharedClassName} whiteSpace="nowrap">
          {friendlyAttachmentType[attachment.type] ?? t('Other')}
        </Table.RowCell>
        <Table.RowCell className={sharedClassName} whiteSpace="nowrap">
          <FileSize bytes={attachment.size} />
        </Table.RowCell>
        <Table.RowCell className={sharedClassName} whiteSpace="nowrap">
          <EventAttachmentActions
            withPreviewButton
            attachment={attachment}
            onDelete={() => onDelete(attachment)}
            onPreviewClick={handlePreviewClick}
            previewIsOpen={previewIsOpen}
            projectSlug={projectSlug}
          />
        </Table.RowCell>
      </Table.Row>
      {previewIsOpen && (
        <Table.Row>
          <Table.FullWidthCell className="preview">
            <InlineEventAttachment
              attachment={attachment}
              projectSlug={projectSlug}
              eventId={attachment.event_id}
            />
          </Table.FullWidthCell>
        </Table.Row>
      )}
    </Fragment>
  );
}

const AttachmentName = styled('div')`
  font-weight: bold;
`;
