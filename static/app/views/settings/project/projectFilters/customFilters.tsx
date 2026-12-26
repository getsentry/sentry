import {Fragment, useState} from 'react';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';
import {IconEdit} from '@sentry/icons/edit';
import {IconSearch} from '@sentry/icons/search';
import {IconShow} from '@sentry/icons/show';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import startCase from 'lodash/startCase';

import {UserAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {Confirm} from '@sentry/scraps/confirm';
import {InfoText} from '@sentry/scraps/info';
import {InputGroup} from '@sentry/scraps/input';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Switch} from '@sentry/scraps/switch';
import {type SortDirection, Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Heading, Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {toast} from '@sentry/scraps/toast';

import {hasEveryAccess} from 'sentry/components/acl/access';
import {Feature} from 'sentry/components/acl/feature';
import {FeatureDisabled} from 'sentry/components/acl/featureDisabled';
import {markLine as createMarkLine} from 'sentry/components/charts/components/markLine';
import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Placeholder} from 'sentry/components/placeholder';
import {TimeSince} from 'sentry/components/timeSince';
import {DATA_CATEGORY_INFO} from 'sentry/constants';
import {t, tn} from 'sentry/locale';
import type {DataCategoryExact} from 'sentry/types/core';
import type {Project} from 'sentry/types/project';
import type {ApiResponse} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {UsageSeries} from 'sentry/views/organizationStats/types';

import type {
  CustomInboundFilter,
  CustomInboundFilterCondition,
  CustomInboundFilterEditor,
} from './customFilterModal';
import {
  customFiltersQueryOptions,
  getCondition,
  getConditionOperator,
  getCustomFilterUrl,
  getDataTypeLabel,
  getErrorDetail,
  NEGATED_OPERATORS,
  openCustomFilterModal,
  OPERATOR_LABELS,
} from './customFilterModal';

// Values a condition shows in the table before the rest fold into a count.
const MAX_VISIBLE_VALUES = 3;
// Values the tooltip of that count lists before it points at the modal, which
// shows them all. A tooltip cannot scroll, so a long list would cover the page.
const MAX_TOOLTIP_VALUES = 10;
const VALUE_TOOLTIP_WIDTH = 360;

// A value laid out for a tooltip: left aligned, since a centered pattern that
// wraps is hard to read. It fills the tooltip width so that a long pattern
// without spaces breaks at the edge instead of running past it.
function ValueText({value}: {value: string}) {
  return (
    <Text monospace size="sm" align="left" display="block">
      {value}
    </Text>
  );
}

function ValueList({
  values,
  total,
  canWrite,
}: {
  canWrite: boolean;
  total: number;
  values: string[];
}) {
  return (
    <Stack gap="xs">
      {values.map((value, index) => (
        <ValueText key={index} value={value} />
      ))}
      {total > values.length && (
        <Text size="sm" variant="muted" align="left">
          {canWrite
            ? t(
                'Showing %s of %s. Edit the filter to see every value.',
                values.length,
                total
              )
            : t(
                'Showing %s of %s. View the filter to see every value.',
                values.length,
                total
              )}
        </Text>
      )}
    </Stack>
  );
}

// How much of a filter's notes the tooltip on its name shows before it points at
// the modal, which shows them all. As with values, a tooltip cannot scroll.
const MAX_TOOLTIP_NOTE_LINES = 10;
const MAX_TOOLTIP_NOTE_LENGTH = 500;

function truncateNote(note: string): {isTruncated: boolean; text: string} {
  const lines = note.split('\n');
  let text = lines.slice(0, MAX_TOOLTIP_NOTE_LINES).join('\n');
  let isTruncated = lines.length > MAX_TOOLTIP_NOTE_LINES;
  if (text.length > MAX_TOOLTIP_NOTE_LENGTH) {
    text = text.slice(0, MAX_TOOLTIP_NOTE_LENGTH);
    isTruncated = true;
  }
  return {isTruncated, text: isTruncated ? `${text.trimEnd()}…` : text};
}

function NoteTooltip({note, canWrite}: {canWrite: boolean; note: string}) {
  const {text, isTruncated} = truncateNote(note);
  return (
    <Stack gap="xs">
      <Text size="sm" align="left" wrap="pre-wrap">
        {text}
      </Text>
      {isTruncated && (
        <Text size="sm" variant="muted" align="left">
          {canWrite
            ? t('Edit the filter to read the full note.')
            : t('View the filter to read the full note.')}
        </Text>
      )}
    </Stack>
  );
}

// A value shrinks to its cell and shows the whole pattern on hover when cut.
function ValueTag({value}: {value: string}) {
  return (
    <Tag variant="muted">
      <InfoText
        mode="overflowOnly"
        aria-label={t('Filter value')}
        title={<ValueText value={value} />}
        maxWidth={VALUE_TOOLTIP_WIDTH}
        monospace
        size="sm"
      >
        {value}
      </InfoText>
    </Tag>
  );
}

// One condition of a filter: its property, its operator unless the values speak
// for themselves, then its values. A match reads "a or b"; a negated one reads
// "a and b", as the search bar does, since the data must match none of them.
function ConditionSummary({
  condition,
  canWrite,
}: {
  canWrite: boolean;
  condition: CustomInboundFilterCondition;
}) {
  const visible = condition.value.slice(0, MAX_VISIBLE_VALUES);
  const hidden = condition.value.slice(MAX_VISIBLE_VALUES);
  const operator = getConditionOperator(condition);
  const joiner = NEGATED_OPERATORS.has(operator) ? t('and') : t('or');

  return (
    <Flex wrap="wrap" gap="xs" align="center">
      <Text size="sm" variant="muted">
        {getCondition(condition.type).label}
      </Text>
      {OPERATOR_LABELS[operator] && (
        <Text size="sm" variant="muted">
          {OPERATOR_LABELS[operator]}
        </Text>
      )}
      {visible.map((value, index) => (
        <Fragment key={index}>
          {index > 0 && (
            <Text size="xs" variant="muted">
              {joiner}
            </Text>
          )}
          <ValueTag value={value} />
        </Fragment>
      ))}
      {hidden.length > 0 && (
        <Fragment>
          <Text size="xs" variant="muted">
            {joiner}
          </Text>
          <Tag variant="muted">
            <InfoText
              size="sm"
              maxWidth={VALUE_TOOLTIP_WIDTH}
              aria-label={t('Filter values')}
              title={
                <ValueList
                  values={hidden.slice(0, MAX_TOOLTIP_VALUES)}
                  total={hidden.length}
                  canWrite={canWrite}
                />
              }
            >
              {tn('%s more', '%s more', hidden.length)}
            </InfoText>
          </Tag>
        </Fragment>
      )}
    </Flex>
  );
}

// Window of the per-row sparkline, matching the chart above the table.
const STATS_PERIOD = '30d';
const STATS_INTERVAL = '1d';
const STATS_FIELD = 'sum(quantity)';

// The trend chart keeps this box whatever a row dropped, so that every row in the
// table lines up. The number beside it centers on the same box.
const CHART_HEIGHT = 36;
const CHART_WIDTH = 160;

// Headroom above the tallest bar of a row, which leaves room for the mark line and
// its label. The chart scales to the row it draws, so the same ratio on every row
// puts every tallest bar at one height. The default axis instead rounds a maximum
// below ten up to ten, which makes a row that dropped five look shorter than a row
// that dropped five hundred.
const CHART_HEADROOM = 1.3;

// Plot area inside the chart box. `containLabel` would size it around the labels of
// the row it draws, which puts the bars of one row at a different height from the
// next. Fixed insets hold the baseline at one height, level with the number beside
// it, and keep the right edge clear for the mark line label.
const CHART_GRID = {top: 6, bottom: 6, left: 0, right: 25, containLabel: false};

// The categories a custom filter drops data in. `error` covers default and security
// events too, which the stats endpoint folds into it. Transactions, replays, and
// profile chunks are here because Relay reads an error's release field on those as
// well, so a release condition drops them alongside errors. Byte categories, such as
// `log_byte`, report the same data a second time in bytes, so counting them would
// multiply what a filter dropped.
const STATS_CATEGORIES = [
  'error',
  'transaction',
  'replay',
  'profile_chunk',
  'span',
  'log_item',
  'trace_metric',
];

// A custom filter reports under this reason in ingest outcomes, followed by its id.
// The backend builds the same string when it sends the filter to Relay.
const OUTCOMES_REASON_PREFIX = 'custom-inbound-filter:';

// A row that holds a legacy list reports under the id of that list instead.
function getOutcomesReason(filter: CustomInboundFilter): string {
  return filter.legacyFilter ?? `${OUTCOMES_REASON_PREFIX}${filter.id}`;
}

// What one filter dropped, per data category. A filter drops errors, logs, or trace
// metrics, and each of those counts under its own category in ingest outcomes.
type SeriesByCategory = Map<string, number[]>;

type FilteredStats = {intervals: string[]; seriesByReason: Map<string, SeriesByCategory>};

// One request covers the whole table, so index the outcomes by the reason a row
// reports under before the table reads them.
function selectFilteredStats({json}: ApiResponse<UsageSeries>): FilteredStats {
  const seriesByReason = new Map<string, SeriesByCategory>();

  for (const group of json.groups) {
    const reason = String(group.by.reason ?? '');
    const category = String(group.by.category ?? '');
    const byCategory = seriesByReason.get(reason) ?? new Map<string, number[]>();

    byCategory.set(category, group.series[STATS_FIELD] ?? []);
    seriesByReason.set(reason, byCategory);
  }

  return {intervals: json.intervals, seriesByReason};
}

function getCategoryName(category: string): string {
  const info = DATA_CATEGORY_INFO[category as DataCategoryExact];
  return startCase(info?.displayName ?? category);
}

// The categories a filter dropped data in, largest first, so that the tallest one
// sits at the bottom of the stack.
function getCategorySeries(seriesByCategory: SeriesByCategory | undefined) {
  return Array.from(seriesByCategory ?? [], ([category, values]) => ({
    category,
    values,
    total: values.reduce((sum, value) => sum + value, 0),
  }))
    .filter(({total}) => total > 0)
    .sort((a, b) => b.total - a.total);
}

// Renders the trend and the total, one table cell each.
function FilteredVolumeCells({
  intervals,
  seriesByCategory,
  isPending,
  isError,
}: {
  intervals: string[];
  isError: boolean;
  isPending: boolean;
  seriesByCategory: SeriesByCategory | undefined;
}) {
  const theme = useResolvedTheme();

  if (isPending) {
    return (
      <Fragment>
        <Table.RowCell>
          <Placeholder height={`${CHART_HEIGHT}px`} width={`${CHART_WIDTH}px`} />
        </Table.RowCell>
        <Table.RowCell>
          <Flex height={`${CHART_HEIGHT}px`} align="center">
            <Placeholder height="16px" width="40px" />
          </Flex>
        </Table.RowCell>
      </Fragment>
    );
  }

  if (isError) {
    return (
      <Fragment>
        <Table.RowCell>
          <Flex height={`${CHART_HEIGHT}px`} align="center">
            <Text variant="muted">{'—'}</Text>
          </Flex>
        </Table.RowCell>
        <Table.RowCell>
          <Flex height={`${CHART_HEIGHT}px`} align="center">
            <Text variant="muted">{'—'}</Text>
          </Flex>
        </Table.RowCell>
      </Fragment>
    );
  }

  const categories = getCategorySeries(seriesByCategory);
  const total = categories.reduce(
    (sum, {total: categoryTotal}) => sum + categoryTotal,
    0
  );

  // The mark line sits at the tallest stack, which is higher than any one category.
  // A filter that dropped nothing keeps the empty chart, and shows no mark line.
  const peak = Math.max(
    0,
    ...intervals.map((_, index) =>
      categories.reduce((sum, {values}) => sum + (values[index] ?? 0), 0)
    )
  );

  const markLine = createMarkLine({
    silent: true,
    animation: false,
    lineStyle: {
      color: theme.tokens.border.transparent.neutral.moderate,
      type: [4, 3], // Sets line type to "dashed" with 4 length and 3 gap
      opacity: 0.6,
      cap: 'round', // Rounded edges for the dashes
    },
    data: [{yAxis: peak}],
    label: {
      show: true,
      position: 'end',
      opacity: 1,
      color: theme.tokens.content.secondary,
      fontFamily: 'Rubik',
      fontSize: 10,
      formatter: formatAbbreviatedNumber(peak),
    },
  });

  // A category keeps one color in every row, so a color means the same data type all
  // down the table. A color picked by rank would change with what else a row dropped.
  const palette = theme.chart.getColorPalette(STATS_CATEGORIES.length - 1);
  const colors = categories.length
    ? categories.map(
        ({category}) =>
          palette[STATS_CATEGORIES.indexOf(category)] ??
          theme.tokens.graphics.neutral.moderate
      )
    : [palette[0]];

  const series = categories.length
    ? categories.map(({category, values}, index) => ({
        seriesName: getCategoryName(category),
        markLine: index === 0 && peak > 0 ? markLine : undefined,
        data: intervals.map((name, i) => ({name, value: values[i] ?? 0})),
      }))
    : [{seriesName: t('Filtered'), data: intervals.map(name => ({name, value: 0}))}];

  return (
    <Fragment>
      <Table.RowCell>
        <Container
          width={`${CHART_WIDTH}px`}
          height={`${CHART_HEIGHT}px`}
          role="img"
          aria-label={t('Filtered volume trend, peak %s', formatAbbreviatedNumber(peak))}
        >
          <MiniBarChart
            stacked
            animateBars
            showXAxisLine
            showMarkLineLabel
            hideZeros
            isGroupedByDate
            showTimeInTooltip
            height={CHART_HEIGHT}
            barOpacity={1}
            hideDelay={50}
            markLineLabelSide="right"
            grid={CHART_GRID}
            colors={colors}
            tooltip={{appendToBody: true}}
            yAxisMax={peak > 0 ? peak * CHART_HEADROOM : undefined}
            series={series}
          />
        </Container>
      </Table.RowCell>
      <Table.RowCell>
        <Flex height={`${CHART_HEIGHT}px`} align="center">
          <Text tabular variant={total === 0 ? 'muted' : 'primary'}>
            {formatAbbreviatedNumber(total)}
          </Text>
        </Flex>
      </Table.RowCell>
    </Fragment>
  );
}

const CUSTOM_INBOUND_FILTER_EDITOR_SIZE = 16;

// Who last saved a filter, shown before the time of that save.
function EditorAvatar({editor}: {editor: CustomInboundFilterEditor | null}) {
  if (editor === null) {
    return <Container width={`${CUSTOM_INBOUND_FILTER_EDITOR_SIZE}px`} flexShrink={0} />;
  }

  return <UserAvatar user={editor} size={CUSTOM_INBOUND_FILTER_EDITOR_SIZE} hasTooltip />;
}

function matchesQuery(filter: CustomInboundFilter, query: string) {
  const needle = query.trim().toLowerCase();
  if (needle === '') {
    return true;
  }
  const haystack = [
    filter.name ?? '',
    filter.notes ?? '',
    getDataTypeLabel(filter),
    ...filter.conditions.flatMap(condition => [
      getCondition(condition.type).label,
      ...condition.value,
    ]),
  ];
  return haystack.some(field => field.toLowerCase().includes(needle));
}

// Columns the table can sort by. Conditions and Trend have no single value
// to order rows by (Trend shows the same volume Filtered totals), and the
// list endpoint returns every filter, so sorting happens on the client.
export type CustomFilterSortField =
  | 'active'
  | 'name'
  | 'dataType'
  | 'filtered'
  | 'created'
  | 'edited';

export type CustomFilterSort = {direction: SortDirection; field: CustomFilterSortField};

// The direction a column sorts in on its first click: names read A to Z,
// while the columns people scan for "most" or "newest" start descending.
const DEFAULT_SORT_DIRECTION: Record<CustomFilterSortField, SortDirection> = {
  active: 'desc',
  name: 'asc',
  dataType: 'asc',
  filtered: 'desc',
  created: 'desc',
  edited: 'desc',
};

export function getNextCustomFilterSort(
  field: CustomFilterSortField,
  sort: CustomFilterSort | null
): CustomFilterSort {
  if (sort?.field !== field) {
    return {field, direction: DEFAULT_SORT_DIRECTION[field]};
  }
  return {field, direction: sort.direction === 'asc' ? 'desc' : 'asc'};
}

export function sortCustomFilters(
  filters: CustomInboundFilter[],
  sort: CustomFilterSort | null,
  filteredTotal: (filter: CustomInboundFilter) => number
): CustomInboundFilter[] {
  if (!sort) {
    return filters;
  }
  const compare = (a: CustomInboundFilter, b: CustomInboundFilter): number => {
    switch (sort.field) {
      case 'active':
        return Number(a.active) - Number(b.active);
      case 'name':
        return (a.name ?? '').localeCompare(b.name ?? '');
      case 'dataType':
        return getDataTypeLabel(a).localeCompare(getDataTypeLabel(b));
      case 'filtered':
        return filteredTotal(a) - filteredTotal(b);
      case 'created':
        return a.dateCreated.localeCompare(b.dateCreated);
      case 'edited':
        return a.dateUpdated.localeCompare(b.dateUpdated);
      default:
        return 0;
    }
  };
  const sign = sort.direction === 'asc' ? 1 : -1;
  // toSorted is stable, so ties keep creation order.
  return filters.toSorted((a, b) => sign * compare(a, b));
}

// Says why the filters are not applied. On SaaS the getsentry override names the
// plan that includes them and offers an upgrade; elsewhere the generic alert shows.
// Renders nothing while the project has the plan feature.
function PlanAlert({project}: {project: Project}) {
  return (
    <Feature
      features="projects:custom-inbound-filters"
      overrideName="feature-disabled:custom-inbound-filters"
      project={project}
      renderDisabled={({children, ...props}) => {
        if (typeof children === 'function') {
          return children({
            ...props,
            renderDisabled: p => (
              <FeatureDisabled
                alert
                featureName={t('Custom Inbound Filters')}
                features={p.features}
                message={t(
                  'Custom inbound filters are not enabled on your Sentry installation. Saved filters are kept but not applied.'
                )}
              />
            ),
          });
        }
        return null;
      }}
    >
      {({hasFeature, renderDisabled, ...props}) =>
        !hasFeature && typeof renderDisabled === 'function'
          ? renderDisabled({...props, hasFeature, children: null})
          : null
      }
    </Feature>
  );
}

function SortableHeader({
  field,
  label,
  sort,
  onSort,
}: {
  field: CustomFilterSortField;
  label: string;
  onSort: (field: CustomFilterSortField) => void;
  sort: CustomFilterSort | null;
}) {
  return (
    <Table.HeaderCell
      divider={false}
      sort={sort?.field === field ? sort.direction : undefined}
      handleSortClick={() => onSort(field)}
    >
      {label}
    </Table.HeaderCell>
  );
}

export function CustomFilters({project}: {project: Project}) {
  const organization = useOrganization();
  const queryClient = useQueryClient();
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<CustomFilterSort | null>(null);

  // Relay applies the filters only with the plan feature, and the API refuses
  // writes without it. The table still lists the filters, marked as not applied,
  // so an organization that left the plan sees what comes back on upgrade.
  // Without either, a row opens read only, so its conditions can still be read.
  const hasPlanFeature = project.features.includes('custom-inbound-filters');
  const hasUpdatedByColumns = organization.features.includes(
    'inbound-filters-updated-by'
  );
  const hasWriteAccess = hasEveryAccess(['project:write'], {organization, project});
  let addDisabledReason: string | undefined;
  let editDisabledReason: string | undefined;
  if (!hasPlanFeature) {
    addDisabledReason = t('Your plan does not include custom inbound filters.');
    editDisabledReason = addDisabledReason;
  } else if (!hasWriteAccess) {
    addDisabledReason = t('You need project write access to add filters.');
    editDisabledReason = t('You need project write access to edit filters.');
  }
  const canWrite = editDisabledReason === undefined;
  const queryOptions = customFiltersQueryOptions(organization, project);
  const {queryKey} = queryOptions;

  const {data: filters = [], isPending, isError, refetch} = useQuery(queryOptions);

  const {
    data: stats,
    isPending: isStatsPending,
    isError: isStatsError,
  } = useQuery({
    ...apiOptions.as<UsageSeries>()('/organizations/$organizationIdOrSlug/stats_v2/', {
      path: {organizationIdOrSlug: organization.slug},
      query: {
        project: project.id,
        outcome: 'filtered',
        field: STATS_FIELD,
        category: STATS_CATEGORIES,
        groupBy: ['reason', 'category'],
        interval: STATS_INTERVAL,
        statsPeriod: STATS_PERIOD,
      },
      staleTime: Infinity,
    }),
    select: selectFilteredStats,
  });

  const invalidate = () => queryClient.invalidateQueries({queryKey});

  const toggleMutation = useMutation({
    mutationFn: (filter: CustomInboundFilter) =>
      fetchMutation<CustomInboundFilter>({
        method: 'PUT',
        url: getCustomFilterUrl(organization, project, filter.id),
        data: {active: !filter.active},
      }),
    onSuccess: () => invalidate(),
    onError: error => {
      toast.error(getErrorDetail(error, t('Unable to update filter')));
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) =>
      fetchMutation({
        method: 'DELETE',
        url: getCustomFilterUrl(organization, project, id),
      }),
    onSuccess: () => {
      toast.success(t('Filter deleted'));
      invalidate();
    },
    onError: error => {
      toast.error(getErrorDetail(error, t('Unable to delete filter')));
    },
  });

  const handleToggleActive = (filter: CustomInboundFilter) =>
    toggleMutation.mutate(filter);

  const handleDelete = (id: string) => deleteMutation.mutate(id);

  const filteredTotal = (filter: CustomInboundFilter) =>
    getCategorySeries(stats?.seriesByReason.get(getOutcomesReason(filter))).reduce(
      (sum, {total}) => sum + total,
      0
    );
  const visibleFilters = sortCustomFilters(
    filters.filter(filter => matchesQuery(filter, query)),
    sort,
    filteredTotal
  );

  return (
    <Stack gap="lg">
      <Heading as="h2" size="md">
        {t('Custom Inbound Filters')}
      </Heading>
      <PlanAlert project={project} />
      <Flex gap="md" align="center">
        <Flex flex={1}>
          <InputGroup style={{width: '100%'}}>
            <InputGroup.LeadingItems disablePointerEvents>
              <IconSearch size="sm" />
            </InputGroup.LeadingItems>
            <InputGroup.Input
              size="sm"
              aria-label={t('Search filters')}
              placeholder={t('Search filters')}
              value={query}
              onChange={e => setQuery(e.target.value)}
            />
          </InputGroup>
        </Flex>
        <Button
          size="sm"
          variant="primary"
          icon={<IconAdd />}
          disabled={!canWrite}
          tooltipProps={canWrite ? undefined : {title: addDisabledReason}}
          onClick={() => openCustomFilterModal({project})}
        >
          {t('Add Filter')}
        </Button>
      </Flex>

      {isError ? (
        <LoadingError onRetry={refetch} />
      ) : isPending ? (
        <LoadingIndicator />
      ) : (
        <Container containerType="inline-size">
          <CustomFiltersTable
            columns={hasUpdatedByColumns ? UPDATED_BY_COLUMNS : CUSTOM_FILTER_COLUMNS}
            customSections
            scrollable
          >
            <Table.Head sticky>
              <Table.HeaderRow>
                <SortableHeader
                  field="active"
                  label={t('Active')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <SortableHeader
                  field="name"
                  label={t('Name')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <SortableHeader
                  field="dataType"
                  label={t('Data Type')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <Table.HeaderCell divider={false}>{t('Conditions')}</Table.HeaderCell>
                <Table.HeaderCell divider={false}>{t('Trend')}</Table.HeaderCell>
                <SortableHeader
                  field="filtered"
                  label={t('Filtered')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <SortableHeader
                  field="created"
                  label={t('Created')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <SortableHeader
                  field="edited"
                  label={t('Edited')}
                  sort={sort}
                  onSort={field =>
                    setSort(current => getNextCustomFilterSort(field, current))
                  }
                />
                <Table.HeaderCell divider={false}>{t('Action')}</Table.HeaderCell>
              </Table.HeaderRow>
            </Table.Head>
            <Table.Body>
              {visibleFilters.length === 0 && (
                <Table.Empty>
                  {filters.length === 0
                    ? t('No custom inbound filters yet')
                    : t('No filters match your search')}
                </Table.Empty>
              )}
              {visibleFilters.map(filter => (
                <Table.Row
                  key={filter.id}
                  variant={filter.active && hasPlanFeature ? 'default' : 'faded'}
                >
                  <Table.RowCell>
                    <Switch
                      aria-label={
                        filter.active ? t('Disable filter') : t('Enable filter')
                      }
                      checked={filter.active}
                      disabled={!canWrite}
                      onChange={() => handleToggleActive(filter)}
                    />
                  </Table.RowCell>
                  <Table.RowCell>
                    {filter.notes ? (
                      <InfoText
                        ellipsis
                        maxWidth={VALUE_TOOLTIP_WIDTH}
                        aria-label={t('Filter notes')}
                        title={<NoteTooltip note={filter.notes} canWrite={canWrite} />}
                      >
                        {filter.name}
                      </InfoText>
                    ) : (
                      <InfoText mode="overflowOnly" title={filter.name}>
                        {filter.name}
                      </InfoText>
                    )}
                  </Table.RowCell>
                  <Table.RowCell>
                    <Text ellipsis variant="muted">
                      {getDataTypeLabel(filter)}
                    </Text>
                  </Table.RowCell>
                  <Table.RowCell>
                    <Stack gap="xs" minWidth="0">
                      {filter.conditions.map((condition, index) => (
                        <Fragment key={index}>
                          {index > 0 && (
                            <Text size="xs" variant="muted">
                              {t('and')}
                            </Text>
                          )}
                          <ConditionSummary condition={condition} canWrite={canWrite} />
                        </Fragment>
                      ))}
                    </Stack>
                  </Table.RowCell>
                  <FilteredVolumeCells
                    intervals={stats?.intervals ?? []}
                    seriesByCategory={stats?.seriesByReason.get(
                      getOutcomesReason(filter)
                    )}
                    isPending={isStatsPending}
                    isError={isStatsError}
                  />
                  <Table.RowCell whiteSpace="nowrap">
                    <TimeSince date={filter.dateCreated} unitStyle="short" />
                  </Table.RowCell>
                  <Table.RowCell whiteSpace="nowrap">
                    {hasUpdatedByColumns ? (
                      <Flex gap="sm" align="center">
                        <EditorAvatar editor={filter.updatedBy} />
                        <TimeSince date={filter.dateUpdated} unitStyle="short" />
                      </Flex>
                    ) : (
                      <TimeSince date={filter.dateUpdated} unitStyle="short" />
                    )}
                  </Table.RowCell>
                  <Table.RowCell>
                    <Flex gap="sm">
                      {canWrite ? (
                        <Button
                          size="sm"
                          variant="transparent"
                          icon={<IconEdit />}
                          aria-label={t('Edit filter')}
                          onClick={() => openCustomFilterModal({project, filter})}
                        />
                      ) : (
                        <Button
                          size="sm"
                          variant="transparent"
                          icon={<IconShow />}
                          aria-label={t('View filter')}
                          tooltipProps={{title: t('View filter')}}
                          onClick={() =>
                            openCustomFilterModal({
                              project,
                              filter,
                              readOnlyReason: editDisabledReason,
                            })
                          }
                        />
                      )}
                      <Confirm
                        priority="danger"
                        disabled={!canWrite}
                        message={t('Are you sure you want to delete this filter?')}
                        onConfirm={() => handleDelete(filter.id)}
                      >
                        <Button
                          size="sm"
                          variant="transparent"
                          icon={<IconDelete />}
                          aria-label={t('Delete filter')}
                          tooltipProps={
                            canWrite ? undefined : {title: editDisabledReason}
                          }
                        />
                      </Confirm>
                    </Flex>
                  </Table.RowCell>
                </Table.Row>
              ))}
            </Table.Body>
          </CustomFiltersTable>
        </Container>
      )}
    </Stack>
  );
}

// A column joins the table only once the conditions still have room to read at that
// width. The dates need the most room, so they go first as the table narrows, then
// the trend, then the total.
const CUSTOM_FILTER_COLUMNS: TableColumnConfig[] = [
  {key: 'active', width: '90px'},
  {key: 'name', width: 'minmax(160px, 1fr)'},
  {key: 'dataType', width: '120px'},
  {key: 'conditions', width: 'minmax(240px, 2fr)'},
  {key: 'trend', visible: {'3xl': true}, width: '190px'},
  {key: 'filtered', visible: {'2xl': true}, width: '90px'},
  {key: 'created', visible: {'5xl': true}, width: '90px'},
  {key: 'edited', visible: {'5xl': true}, width: '90px'},
  {key: 'action', width: '110px'},
];

const UPDATED_BY_COLUMNS: TableColumnConfig[] = CUSTOM_FILTER_COLUMNS.map(column =>
  column.key === 'edited' ? {...column, visible: {'2xl': true}, width: '110px'} : column
);

// A fixed height keeps the search box and the sections below the table in place
// while a search shrinks or grows the list. The grid would otherwise stretch its
// rows to fill the spare height.
const CustomFiltersTable = styled(Table)`
  height: 480px;
  align-content: start;
`;
