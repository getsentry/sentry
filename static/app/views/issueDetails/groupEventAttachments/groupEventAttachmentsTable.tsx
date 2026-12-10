import styled from '@emotion/styled';

import {Table, type TableColumnConfig} from '@sentry/scraps/table';

import {t} from 'sentry/locale';
import type {IssueAttachment} from 'sentry/types/group';

import {GroupEventAttachmentsTableRow} from './groupEventAttachmentsTableRow';

const ATTACHMENT_COLUMNS: TableColumnConfig[] = [
  {key: 'name', width: '1fr'},
  {key: 'type', width: 'min-content'},
  {key: 'size', width: 'min-content'},
  {key: 'actions', width: 'min-content'},
];

type Props = {
  attachments: IssueAttachment[];
  emptyMessage: string;
  groupId: string;
  isLoading: boolean;
  onDelete: (attachment: IssueAttachment) => void;
  projectSlug: string;
};

export function GroupEventAttachmentsTable({
  isLoading,
  attachments,
  projectSlug,
  groupId,
  emptyMessage,
  onDelete,
}: Props) {
  return (
    <AttachmentsSimpleTable
      columns={ATTACHMENT_COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Name')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Type')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Size')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Actions')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {isLoading && <Table.Loading />}
      {!isLoading && attachments.length === 0 && (
        <Table.Empty>{emptyMessage}</Table.Empty>
      )}
      {!isLoading &&
        attachments.map(attachment => (
          <GroupEventAttachmentsTableRow
            key={attachment.id}
            attachment={attachment}
            projectSlug={projectSlug}
            groupId={groupId}
            onDelete={onDelete}
          />
        ))}
    </AttachmentsSimpleTable>
  );
}

const AttachmentsSimpleTable = styled(Table)`
  margin-bottom: 0;

  .preview {
    padding: 0;
  }
  .preview-open {
    border-bottom: none;
  }
`;
