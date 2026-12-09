import {useState} from 'react';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {openConfirmModal} from '@sentry/scraps/confirm';
import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {toast} from '@sentry/scraps/toast';

import {ResultGrid} from 'sentry/components/resultGrid';
import type {Project} from 'sentry/types/project';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

import {openAddManualPauseModal} from 'admin/components/addManualPauseModal';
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

function getPauseUrl(orgId: string, pause: ManualPause) {
  if (pause.project === null) {
    return getApiUrl('/organizations/$organizationIdOrSlug/pause/', {
      path: {organizationIdOrSlug: orgId},
    });
  }
  return getApiUrl(
    '/organizations/$organizationIdOrSlug/projects/$projectIdOrSlug/category-pauses/$category/',
    {
      path: {
        organizationIdOrSlug: orgId,
        projectIdOrSlug: pause.project.slug,
        category: pause.category ?? '',
      },
    }
  );
}

function describePause(pause: ManualPause) {
  if (pause.project === null) {
    return 'all data of every project';
  }
  return `${pause.category ? getCategoryTitleFromApiName(pause.category) : 'all data'} of ${pause.project.slug}`;
}

export function ManualPausesTable({orgId, project}: ManualPausesTableProps) {
  // ResultGrid only fetches on mount, so a new key makes it show the changed pauses.
  const [version, setVersion] = useState(0);
  const reload = () => setVersion(v => v + 1);

  const removeMutation = useMutation({
    mutationFn: (pause: ManualPause) =>
      fetchMutation({method: 'DELETE', url: getPauseUrl(orgId, pause)}),
    onSuccess: () => {
      toast.success('Pause removed. The change can take a few minutes to apply.');
      reload();
    },
    onError: () => {
      toast.error('Failed to remove the pause.');
    },
  });

  const confirmRemove = (pause: ManualPause) =>
    openConfirmModal({
      message: `Start accepting ${describePause(pause)} again?`,
      confirmText: 'Remove Pause',
      onConfirm: () => removeMutation.mutate(pause),
    });

  return (
    <ResultGrid
      key={`${project?.id}-${version}`}
      inPanel
      panelTitle="Ingestion Pauses"
      path={`/_admin/customers/${orgId}/`}
      endpoint={getApiUrl('/_admin/customers/$organizationIdOrSlug/pauses/', {
        path: {organizationIdOrSlug: orgId},
      })}
      defaultParams={project ? {per_page: 10, project: project.id} : {per_page: 10}}
      useQueryString={false}
      buttonGroup={
        <Button
          size="sm"
          onClick={() => openAddManualPauseModal({orgId, project, onSuccess: reload})}
        >
          {project ? 'Pause Data Category' : 'Pause All Projects'}
        </Button>
      }
      columns={[
        {key: 'project', label: 'Project'},
        {key: 'category', label: 'Category'},
        {key: 'reason', label: 'Reason'},
        {key: 'since', label: 'Paused Since', align: 'right'},
        {key: 'actions', label: 'Actions', hideLabel: true, align: 'right'},
      ]}
      columnsForRow={(row: ManualPause) => [
        <Table.RowCell key="project">
          {row.project === null ? (
            'All projects'
          ) : project ? (
            row.project.slug
          ) : (
            <Link to={`/_admin/customers/${orgId}/projects/${row.project.slug}/`}>
              {row.project.slug}
            </Link>
          )}
        </Table.RowCell>,
        <Table.RowCell key="category">
          {row.category ? getCategoryTitleFromApiName(row.category) : 'All categories'}
        </Table.RowCell>,
        <Table.RowCell key="reason">{row.reason}</Table.RowCell>,
        <Table.RowCell key="since" justify="end">
          <DateTime date={row.dateCreated} />
        </Table.RowCell>,
        <Table.RowCell key="actions" justify="end">
          <Button
            size="xs"
            disabled={removeMutation.isPending}
            onClick={() => confirmRemove(row)}
          >
            Remove
          </Button>
        </Table.RowCell>,
      ]}
    />
  );
}
