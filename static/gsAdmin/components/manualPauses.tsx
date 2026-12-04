import {Fragment} from 'react';
import {useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {Alert} from '@sentry/scraps/alert';
import {Link} from '@sentry/scraps/link';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {SimpleTable} from 'sentry/components/tables/simpleTable';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import type {DataCategory, DataCategoryExact} from 'sentry/types/core';
import {apiOptions} from 'sentry/utils/api/apiOptions';

type OrganizationPause = {
  /**
   * The API names of the categories that the pause rejects.
   */
  categories: string[];
  dateCreated: string;
  reason: string;
};

type ProjectPause = {
  category: string;
  dateCreated: string;
  project: {id: string; slug: string | null};
  reason: string;
};

type ManualPauses = {
  /**
   * False while manual pauses are turned off for all organizations. Sentry
   * then accepts the data that the pauses would reject.
   */
  enabled: boolean;
  organizationPause: OrganizationPause | null;
  projectPauses: ProjectPause[];
};

function manualPausesOptions(orgId: string) {
  return apiOptions.as<ManualPauses>()(
    '/_admin/customers/$organizationIdOrSlug/pauses/',
    {path: {organizationIdOrSlug: orgId}, staleTime: 0}
  );
}

/**
 * Maps the API name of a pause category, such as `replay`, to its info.
 */
function getCategoryInfo(apiName: string) {
  return DATA_CATEGORY_INFO[apiName as DataCategoryExact] as
    | (typeof DATA_CATEGORY_INFO)[DataCategoryExact]
    | undefined;
}

function getCategoryTitle(apiName: string) {
  return getCategoryInfo(apiName)?.titleName ?? apiName;
}

function formatSince(dateCreated: string) {
  return `${moment(dateCreated).format('lll')} (${moment(dateCreated).fromNow()})`;
}

function DisabledNotice() {
  return (
    <Alert variant="warning">
      Manual pauses are turned off for all organizations
      (getsentry.quotas.manual-pause.enabled), so Sentry accepts the data that these
      pauses would reject.
    </Alert>
  );
}

type ManualPausesTableProps = {
  orgId: string;
  /**
   * Shows only the pauses that apply to this project: the organization pause
   * and the pauses of the project.
   */
  projectId?: string;
};

/**
 * Lists the manual pauses of an organization, which reject new data with a 429.
 */
export function ManualPausesTable({orgId, projectId}: ManualPausesTableProps) {
  const {data, isPending, isError, refetch} = useQuery(manualPausesOptions(orgId));

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const {organizationPause} = data;
  const projectPauses = data.projectPauses.filter(
    pause => projectId === undefined || pause.project.id === projectId
  );
  const hasPauses = !!organizationPause || projectPauses.length > 0;

  return (
    <Fragment>
      {hasPauses && !data.enabled && <DisabledNotice />}
      <SimpleTable
        aria-label="Ingestion Pauses"
        columns={[
          {key: 'project', width: '1fr'},
          {key: 'category', width: '1fr'},
          {key: 'reason', width: '1fr'},
          {key: 'since', width: '1fr'},
        ]}
        header={
          <SimpleTable.HeaderRow>
            <SimpleTable.HeaderCell>Project</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>Category</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>Reason</SimpleTable.HeaderCell>
            <SimpleTable.HeaderCell>Paused Since</SimpleTable.HeaderCell>
          </SimpleTable.HeaderRow>
        }
      >
        {!hasPauses && <SimpleTable.Empty>No ingestion pauses</SimpleTable.Empty>}
        {organizationPause && (
          <SimpleTable.Row>
            <SimpleTable.RowCell>All projects</SimpleTable.RowCell>
            <SimpleTable.RowCell>
              {organizationPause.categories.map(getCategoryTitle).join(', ') || 'None'}
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>{organizationPause.reason}</SimpleTable.RowCell>
            <SimpleTable.RowCell>
              {formatSince(organizationPause.dateCreated)}
            </SimpleTable.RowCell>
          </SimpleTable.Row>
        )}
        {projectPauses.map(pause => (
          <SimpleTable.Row key={`${pause.project.id}-${pause.category}`}>
            <SimpleTable.RowCell>
              <Link
                to={`/_admin/customers/${orgId}/projects/${pause.project.slug ?? pause.project.id}/`}
              >
                {pause.project.slug ?? pause.project.id}
              </Link>
            </SimpleTable.RowCell>
            <SimpleTable.RowCell>{getCategoryTitle(pause.category)}</SimpleTable.RowCell>
            <SimpleTable.RowCell>{pause.reason}</SimpleTable.RowCell>
            <SimpleTable.RowCell>{formatSince(pause.dateCreated)}</SimpleTable.RowCell>
          </SimpleTable.Row>
        ))}
      </SimpleTable>
    </Fragment>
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
  const {data} = useQuery(manualPausesOptions(orgId));
  if (!data) {
    return null;
  }

  const isCategory = (apiName: string) => getCategoryInfo(apiName)?.plural === category;
  const notEnforced = data.enabled ? '' : ' Not enforced: manual pauses are turned off.';

  const {organizationPause} = data;
  if (organizationPause?.categories.some(isCategory)) {
    return (
      <Alert variant="danger">
        {`Paused for the whole organization since ${formatSince(organizationPause.dateCreated)} (${organizationPause.reason}).${notEnforced}`}
      </Alert>
    );
  }

  const projectSlugs = data.projectPauses
    .filter(pause => isCategory(pause.category))
    .map(pause => pause.project.slug ?? pause.project.id);
  if (projectSlugs.length === 0) {
    return null;
  }
  return (
    <Alert variant="warning">
      {`Paused in ${projectSlugs.length === 1 ? '1 project' : `${projectSlugs.length} projects`}: ${projectSlugs.join(', ')}.${notEnforced}`}
    </Alert>
  );
}
