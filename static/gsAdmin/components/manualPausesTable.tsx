import {DateTime} from '@sentry/scraps/dateTime';
import {Link} from '@sentry/scraps/link';

import {ResultGrid} from 'sentry/components/resultGrid';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';

import {getCategoryTitleFromApiName} from 'admin/utils';
import type {ManualPause} from 'getsentry/types';

type ManualPausesTableProps = {
  orgId: string;
  /**
   * Shows only the pauses that apply to this project, by ID: the organization
   * pause and the pauses of the project.
   */
  projectId?: string;
};

/**
 * Lists the manual pauses of an organization, which reject new data with a 429.
 */
export function ManualPausesTable({orgId, projectId}: ManualPausesTableProps) {
  return (
    <ResultGrid
      // ResultGrid does not refetch when defaultParams change.
      key={projectId}
      inPanel
      panelTitle="Ingestion Pauses"
      path={`/_admin/customers/${orgId}/`}
      endpoint={getApiUrl('/_admin/customers/$organizationIdOrSlug/pauses/', {
        path: {organizationIdOrSlug: orgId},
      })}
      defaultParams={projectId ? {per_page: 10, project: projectId} : {per_page: 10}}
      useQueryString={false}
      columns={[
        {key: 'project', label: 'Project'},
        {key: 'category', label: 'Category'},
        {key: 'reason', label: 'Reason'},
        {key: 'since', label: 'Paused Since', align: 'right'},
      ]}
      columnsForRow={(row: ManualPause) => [
        <SimpleTable.RowCell key="project">
          {row.project ? (
            <Link to={`/_admin/customers/${orgId}/projects/${row.project.slug}/`}>
              {row.project.slug}
            </Link>
          ) : (
            'All projects'
          )}
        </SimpleTable.RowCell>,
        <SimpleTable.RowCell key="category">
          {row.category ? getCategoryTitleFromApiName(row.category) : 'All categories'}
        </SimpleTable.RowCell>,
        <SimpleTable.RowCell key="reason">{row.reason}</SimpleTable.RowCell>,
        <SimpleTable.RowCell key="since" justify="end">
          <DateTime date={row.dateCreated} />
        </SimpleTable.RowCell>,
      ]}
    />
  );
}
