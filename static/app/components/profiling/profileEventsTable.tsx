import {useCallback} from 'react';
import type {Location} from 'history';

import {Link} from '@sentry/scraps/link';
import {COL_WIDTH_UNDEFINED} from '@sentry/scraps/table';

import {Count} from 'sentry/components/count';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {DataGrid} from 'sentry/components/tables/dataGrid';
import type {
  GridColumnOrder,
  GridColumnSortBy,
} from 'sentry/components/tables/dataGrid/types';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import {DURATION_UNITS} from 'sentry/utils/discover/fieldUnits';
import {Container, NumberContainer} from 'sentry/utils/discover/styles';
import type {EventsResults} from 'sentry/utils/profiling/hooks/types';
import {getTableColumnSort} from 'sentry/utils/profiling/tableRenderer';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {profilesRouteWithQuery} from 'sentry/views/performance/transactionSummary/transactionProfiles/utils';

interface ProfileEventsTableProps<F extends FieldType> {
  columns: readonly F[];
  data: EventsResults<F> | null;
  error: string | null;
  isLoading: boolean;
  sort: GridColumnSortBy<F>;
  sortableColumns?: Set<F>;
}

export function ProfileEventsTable<F extends FieldType>(
  props: ProfileEventsTableProps<F>
) {
  const location = useLocation();
  const organization = useOrganization();
  const {projects} = useProjects();

  const generateSortLink = useCallback(
    (column: F) => () => {
      let dir = 'desc';
      if (column === props.sort.key && props.sort.order === dir) {
        dir = 'asc';
      }
      return {
        ...location,
        query: {...location.query, sort: dir === 'asc' ? column : `-${column}`},
      };
    },
    [location, props.sort]
  );

  return (
    <DataGrid
      isLoading={props.isLoading}
      error={props.error}
      data={props.data?.data ?? []}
      columnOrder={props.columns.map(field => getColumnOrder(field))}
      grid={{
        getColumnSort: getTableColumnSort<F>({
          currentSort: props.sort,
          generateSortLink,
          rightAlignedColumns: getRightAlignedColumns(props.columns),
          sortableColumns: props.sortableColumns,
        }),
        renderBodyCell: renderTableBody(props.data?.meta ?? {fields: {}, units: {}}, {
          location,
          organization,
          projects,
        }),
      }}
    />
  );
}

type RenderBagger = {location: Location; organization: Organization; projects: Project[]};

function renderTableBody<F extends FieldType>(
  meta: EventsResults<F>['meta'],
  baggage: RenderBagger
) {
  function _renderTableBody(column: GridColumnOrder<F>, dataRow: Record<F, any>) {
    return (
      <ProfileEventsCell
        meta={meta}
        baggage={baggage}
        column={column}
        dataRow={dataRow}
      />
    );
  }

  return _renderTableBody;
}

interface ProfileEventsCellProps<F extends FieldType> {
  baggage: RenderBagger;
  column: GridColumnOrder<F>;
  dataRow: Record<string, any>;
  meta: EventsResults<F>['meta'];
}

function ProfileEventsCell<F extends FieldType>(props: ProfileEventsCellProps<F>) {
  const key = props.column.key;
  const value = props.dataRow[key];
  const columnType = props.meta.fields[key];
  const columnUnit = props.meta.units[key];

  if (key === 'project.id') {
    const project = getProjectForRow(props.baggage, props.dataRow);

    if (!defined(project)) {
      // should never happen but just in case
      return <Container>{t('n/a')}</Container>;
    }

    return (
      <Container>
        <ProjectBadge project={project} avatarSize={16} />
      </Container>
    );
  }

  if (key === 'transaction') {
    const project = getProjectForRow(props.baggage, props.dataRow);

    if (defined(project)) {
      const linkToSummary = profilesRouteWithQuery({
        query: props.baggage.location.query,
        organization: props.baggage.organization,
        projectID: project.id,
        transaction: props.dataRow.transaction,
      });

      return (
        <Container>
          <Link
            to={linkToSummary}
            onClick={() =>
              trackAnalytics('profiling_views.landing.tab.transaction_click', {
                organization: props.baggage.organization,
              })
            }
          >
            {props.dataRow.transaction}
          </Link>
        </Container>
      );
    }

    // let this fall through and use one of the other renderers
  }

  switch (columnType) {
    case 'integer':
    case 'number':
      return (
        <NumberContainer>
          <Count value={value} />
        </NumberContainer>
      );
    case 'duration': {
      const multiplier = columnUnit ? (DURATION_UNITS[columnUnit] ?? 1) : 1;
      return (
        <NumberContainer>
          <PerformanceDuration milliseconds={value * multiplier} abbreviation />
        </NumberContainer>
      );
    }
    default:
      return <Container>{value}</Container>;
  }
}

function getProjectForRow<F extends FieldType>(
  baggage: ProfileEventsCellProps<F>['baggage'],
  dataRow: ProfileEventsCellProps<F>['dataRow']
) {
  let project: Project | undefined;

  if (defined(dataRow['project.id'])) {
    const projectId = dataRow['project.id'].toString();
    project = baggage.projects.find(proj => proj.id === projectId);
  }

  return project ?? null;
}

type FieldType =
  | 'transaction'
  | 'project.id'
  | 'p50()'
  | 'p75()'
  | 'p95()'
  | 'p99()'
  | 'count()';

const RIGHT_ALIGNED_FIELDS = new Set<FieldType>([
  'p50()',
  'p75()',
  'p95()',
  'p99()',
  'count()',
]);

const COLUMN_ORDERS: {[F in FieldType]: GridColumnOrder<F>} = {
  transaction: {key: 'transaction', name: t('Transaction'), width: COL_WIDTH_UNDEFINED},
  'project.id': {key: 'project.id', name: t('Project'), width: COL_WIDTH_UNDEFINED},
  'p50()': {key: 'p50()', name: t('P50()'), width: COL_WIDTH_UNDEFINED},
  'p75()': {key: 'p75()', name: t('P75()'), width: COL_WIDTH_UNDEFINED},
  'p95()': {key: 'p95()', name: t('P95()'), width: COL_WIDTH_UNDEFINED},
  'p99()': {key: 'p99()', name: t('P99()'), width: COL_WIDTH_UNDEFINED},
  'count()': {key: 'count()', name: t('Count()'), width: COL_WIDTH_UNDEFINED},
};

function getColumnOrder<F extends FieldType>(field: F): GridColumnOrder<F> {
  return COLUMN_ORDERS[field];
}

function getRightAlignedColumns<F extends FieldType>(columns: readonly F[]): Set<F> {
  return new Set(columns.filter(col => RIGHT_ALIGNED_FIELDS.has(col)));
}
