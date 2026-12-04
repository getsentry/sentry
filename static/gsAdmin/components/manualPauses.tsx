import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {Link} from '@sentry/scraps/link';

import {ResultGrid} from 'sentry/components/resultGrid';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {DataCategory} from 'sentry/types/core';
import {apiOptions, selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';

type ManualPause = {
  /**
   * The API name of the paused category. Null for an organization pause, which
   * pauses every category that can be paused.
   */
  category: string | null;
  dateCreated: string;
  id: string;
  /**
   * Null for an organization pause.
   */
  project: {id: string; slug: string | null} | null;
  reason: string;
};

const MAX_LISTED_PROJECTS = 3;

function getCategoryTitle(apiName: string) {
  return (
    Object.values(DATA_CATEGORY_INFO).find(info => info.name === apiName)?.titleName ??
    apiName
  );
}

function formatSince(dateCreated: string) {
  return `${moment(dateCreated).format('lll')} (${moment(dateCreated).fromNow()})`;
}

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
            <Link
              to={`/_admin/customers/${orgId}/projects/${row.project.slug ?? row.project.id}/`}
            >
              {row.project.slug ?? row.project.id}
            </Link>
          ) : (
            'All projects'
          )}
        </SimpleTable.RowCell>,
        <SimpleTable.RowCell key="category">
          {row.category ? getCategoryTitle(row.category) : 'All categories'}
        </SimpleTable.RowCell>,
        <SimpleTable.RowCell key="reason">{row.reason}</SimpleTable.RowCell>,
        <SimpleTable.RowCell key="since" justify="end">
          {formatSince(row.dateCreated)}
        </SimpleTable.RowCell>,
      ]}
    />
  );
}

type CategoryPauseNoticeProps = {
  /**
   * The plural name of the category, as in the subscription's categories.
   */
  category: DataCategory;
  orgId: string;
};

/**
 * Shows that an organization or some of its projects reject new data of a category.
 */
export function CategoryPauseNotice({orgId, category}: CategoryPauseNoticeProps) {
  const apiName = Object.values(DATA_CATEGORY_INFO).find(
    info => info.plural === category
  )?.name;
  const {data} = useQuery({
    ...apiOptions.as<ManualPause[]>()('/_admin/customers/$organizationIdOrSlug/pauses/', {
      path: {organizationIdOrSlug: orgId},
      query: {category: apiName, per_page: MAX_LISTED_PROJECTS},
      staleTime: 0,
    }),
    select: selectJsonWithHeaders,
    enabled: apiName !== undefined,
  });
  if (!data || apiName === undefined) {
    return null;
  }

  // The organization pause, which has no project, comes first.
  const organizationPause = data.json[0]?.project === null ? data.json[0] : undefined;
  if (organizationPause) {
    return (
      <Alert variant="danger">
        {`Paused for the whole organization since ${formatSince(organizationPause.dateCreated)} (${organizationPause.reason}).`}
      </Alert>
    );
  }

  const projectCount = Number(data.headers['X-Hits'] ?? data.json.length);
  if (projectCount === 0) {
    return null;
  }

  const listed = data.json
    .slice(0, MAX_LISTED_PROJECTS)
    .map(pause => pause.project?.slug ?? pause.project?.id);
  const more =
    projectCount > listed.length ? ` and ${projectCount - listed.length} more` : '';
  return (
    <Alert variant="warning">
      {`Paused in ${projectCount === 1 ? '1 project' : `${projectCount} projects`}: ${listed.join(', ')}${more}.`}
    </Alert>
  );
}
