import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {toast} from '@sentry/scraps/toast';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import type {Project} from 'sentry/types/project';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';

import {openAddManualPauseModal} from 'admin/components/addManualPauseModal';
import {
  manualPausesApiOptions,
  manualPausesQueryFilter,
  removeManualPauseMutationOptions,
} from 'admin/components/manualPauseQueries';
import {getCategoryTitleFromApiName} from 'admin/utils';
import type {ManualPause} from 'getsentry/types';

type ManualPausesTableProps = {
  orgId: string;
  /**
   * Shows only the pauses that apply to this project: the organization pause
   * and the pauses of the project. Adding a pause then pauses a data category
   * of the project instead of the organization.
   */
  project?: Pick<Project, 'id' | 'slug'>;
};

const COLUMNS: TableColumnConfig[] = [
  {key: 'project', width: 'minmax(min-content, auto)'},
  {key: 'category', width: 'minmax(min-content, auto)'},
  {key: 'reason', width: 'minmax(min-content, auto)'},
  {key: 'since', width: 'minmax(min-content, auto)'},
  {key: 'actions', width: 'max-content'},
];

export function ManualPausesTable({orgId, project}: ManualPausesTableProps) {
  const queryClient = useQueryClient();
  const [cursor, setCursor] = useState<string | undefined>();

  const {data, isPending, isError} = useQuery({
    ...manualPausesApiOptions({orgId, projectId: project?.id, cursor}),
    select: selectJsonWithHeaders,
  });

  const removeMutation = useMutation({
    ...removeManualPauseMutationOptions(orgId),
    onSuccess: () => {
      toast.success('Pause removed. The change can take a few minutes to apply.');
      queryClient.invalidateQueries(manualPausesQueryFilter(orgId));
    },
    onError: () => {
      toast.error('Failed to remove the pause.');
    },
  });

  const confirmRemove = (pause: ManualPause) =>
    openConfirmModal({
      message:
        pause.project === null
          ? 'Start accepting all data of every project again?'
          : `Start accepting ${getCategoryTitleFromApiName(pause.category ?? '')} of ${pause.project.slug} again?`,
      confirmText: 'Remove Pause',
      onConfirm: () => removeMutation.mutate(pause),
    });

  return (
    <Fragment>
      <Panel>
        <PanelHeader hasButtons>
          Ingestion Pauses
          <Button size="sm" onClick={() => openAddManualPauseModal({orgId, project})}>
            Add Pause
          </Button>
        </PanelHeader>
        <PausesTable
          aria-label="Ingestion Pauses"
          columns={COLUMNS}
          header={
            <PausesHeaderRow>
              <Table.HeaderCell>Project</Table.HeaderCell>
              <Table.HeaderCell>Category</Table.HeaderCell>
              <Table.HeaderCell>Reason</Table.HeaderCell>
              <Table.HeaderCell align="right">Paused Since</Table.HeaderCell>
              <Table.HeaderCell aria-label="Actions" />
            </PausesHeaderRow>
          }
        >
          {isPending ? (
            <Table.Empty>
              <LoadingIndicator />
            </Table.Empty>
          ) : isError ? (
            <Table.Error message="Failed to load the pauses." />
          ) : data.json.length === 0 ? (
            <Table.Empty>No pauses</Table.Empty>
          ) : (
            data.json.map(row => (
              <Table.Row key={row.id}>
                <Table.RowCell>
                  {row.project === null ? (
                    'All projects'
                  ) : project ? (
                    row.project.slug
                  ) : (
                    <Link to={`/_admin/customers/${orgId}/projects/${row.project.slug}/`}>
                      {row.project.slug}
                    </Link>
                  )}
                </Table.RowCell>
                <Table.RowCell>
                  {row.category
                    ? getCategoryTitleFromApiName(row.category)
                    : 'All categories'}
                </Table.RowCell>
                <Table.RowCell>{row.reason}</Table.RowCell>
                <Table.RowCell justify="end">
                  <DateTime date={row.dateCreated} />
                </Table.RowCell>
                <Table.RowCell justify="end">
                  <Button
                    size="xs"
                    disabled={removeMutation.isPending}
                    onClick={() => confirmRemove(row)}
                  >
                    Remove
                  </Button>
                </Table.RowCell>
              </Table.Row>
            ))
          )}
        </PausesTable>
      </Panel>
      <Pagination {...getPaginationProps(data?.headers.Link)} onCursor={setCursor} />
    </Fragment>
  );
}

const PausesTable = styled(Table)`
  border: none;
  border-radius: 0 0 calc(${p => p.theme.radius.md} - 1px)
    calc(${p => p.theme.radius.md} - 1px);
`;

const PausesHeaderRow = styled(Table.HeaderRow)`
  border-radius: 0;
`;
