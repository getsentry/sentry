import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {useQuery} from '@tanstack/react-query';
import {parseAsString, parseAsStringLiteral, useQueryStates} from 'nuqs';

import {ProjectAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {
  Flex,
  Stack,
  useResponsivePropValue,
  type Responsive,
} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Table, type SortDirection, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {t, tct} from 'sentry/locale';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {getPaginationProps} from 'sentry/utils/pagination';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjectFromId} from 'sentry/utils/useProjectFromId';
import {TopBar} from 'sentry/views/navigation/topBar';

import {ClassifierActivity, getActivityLabelSizer} from './components/classifierActivity';
import {ClassifierSearch} from './components/classifierSearch';
import {ResultAttributeName} from './components/resultAttributeName';
import {classifierListApiOptions} from './hooks/classifierApiOptions';
import {
  type ClassifierListStatsResult,
  useClassifierListStats,
} from './hooks/useClassifierListStats';
import {CLASSIFIER_LIST_STATS_PERIOD} from './constants';
import type {TelemetryClassifier} from './types';
import {getClassifierDetailPath, getDatasetLabel, getNewClassifierPath} from './utils';

const CLASSIFIERS_PER_PAGE = 25;

// Design prototype: the list API has no sort param, so sorting happens on the
// client and only reorders the current page.
const SORT_KEYS = ['name', 'attribute', 'data-type'] as const;
type SortKey = (typeof SORT_KEYS)[number];

const searchParsers = {
  query: parseAsString.withDefault(''),
  cursor: parseAsString,
  sort: parseAsStringLiteral(SORT_KEYS),
  sortDir: parseAsStringLiteral(['asc', 'desc'] as const),
};

function getSortValue(classifier: TelemetryClassifier, key: SortKey): string {
  switch (key) {
    case 'attribute':
      return classifier.resultAttribute;
    case 'data-type':
      return getDatasetLabel(classifier.dataset);
    case 'name':
    default:
      return classifier.name;
  }
}

function sortClassifiers(
  classifiers: TelemetryClassifier[],
  key: SortKey | null,
  direction: SortDirection
): TelemetryClassifier[] {
  if (!key) {
    return classifiers;
  }
  const sorted = classifiers.toSorted((a, b) =>
    getSortValue(a, key).localeCompare(getSortValue(b, key), undefined, {
      sensitivity: 'base',
    })
  );
  return direction === 'desc' ? sorted.reverse() : sorted;
}

const ACTIVITY_COLUMN_VISIBLE: Responsive<boolean> = {zero: false, '2xl': true};

const CLASSIFIER_COLUMNS: TableColumnConfig[] = [
  {key: 'name', resizable: true, width: 'minmax(280px, 1fr)'},
  {key: 'attribute', resizable: true, visible: {md: true}, width: 240},
  {key: 'activity', resizable: true, visible: ACTIVITY_COLUMN_VISIBLE, width: 180},
  {key: 'data-type', visible: {sm: true}, width: 130},
];

function CreateClassifierMenu() {
  const organization = useOrganization();
  const pathname = getNewClassifierPath(organization.slug);

  return (
    <DropdownMenu
      position="bottom-end"
      minMenuWidth={260}
      items={[
        {
          key: 'conversation',
          label: tct('Classifier on [dataset:conversations]', {dataset: <strong />}),
          textValue: t('Classifier on conversations'),
          to: {pathname, query: {dataset: 'conversation'}},
        },
        {
          key: 'trace_spans',
          label: tct('Classifier on [dataset:spans]', {dataset: <strong />}),
          textValue: t('Classifier on spans'),
          disabled: true,
          tooltip: t('Span classifiers are coming soon.'),
          trailingItems: <Tag variant="muted">{t('Coming soon')}</Tag>,
        },
      ]}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          showChevron={false}
          {...triggerProps}
          variant="primary"
          icon={<IconAdd />}
        >
          {t('Create')}
        </OverlayTrigger.Button>
      )}
    />
  );
}

function ClassifierRow({
  activityLabelSizer,
  classifier,
  stats,
}: {
  activityLabelSizer: string;
  classifier: TelemetryClassifier;
  stats: ClassifierListStatsResult;
}) {
  const organization = useOrganization();
  const project = useProjectFromId({project_id: classifier.projectId});
  const isDisabled = classifier.status === 'disabled';

  return (
    <Table.Row variant={isDisabled ? 'faded' : 'default'}>
      <Table.RowCell>
        <Stack gap="xs" minWidth="0">
          <Flex align="center" gap="sm" minWidth="0">
            {isDisabled && <Tag variant="muted">{t('Disabled')}</Tag>}
            <ClassifierLink
              to={getClassifierDetailPath(organization.slug, classifier.id)}
            >
              <Text variant="inherit" ellipsis>
                {classifier.name}
              </Text>
            </ClassifierLink>
          </Flex>
          {project && (
            <Flex align="center" gap="xs" minWidth="0">
              <ProjectAvatar project={project} size={16} />
              <Text size="xs" variant="muted" density="compressed" ellipsis>
                {project.slug}
              </Text>
            </Flex>
          )}
        </Stack>
      </Table.RowCell>
      <Table.RowCell>
        <ResultAttributeName
          resultAttribute={classifier.resultAttribute}
          monospace
          size="sm"
          density="compressed"
        />
      </Table.RowCell>
      <Table.RowCell>
        <ClassifierActivity result={stats} labelSizer={activityLabelSizer} />
      </Table.RowCell>
      <Table.RowCell>
        <Tag variant="muted">{getDatasetLabel(classifier.dataset)}</Tag>
      </Table.RowCell>
    </Table.Row>
  );
}

function ClassifiersTable() {
  const organization = useOrganization();
  const {selection, isReady} = usePageFilters();
  const [{query, cursor, sort, sortDir}, setSearchParams] = useQueryStates(searchParsers);
  const direction: SortDirection = sortDir ?? 'asc';

  const {data, isPending, isError, refetch} = useQuery({
    ...classifierListApiOptions(organization.slug, {
      project: selection.projects,
      query: query || undefined,
      cursor: cursor ?? undefined,
      per_page: CLASSIFIERS_PER_PAGE,
    }),
    enabled: isReady,
    select: selectJsonWithHeaders,
  });

  const classifiers = sortClassifiers(data?.json ?? [], sort, direction);

  const getSortProps = (key: SortKey) => ({
    sort: sort === key ? direction : undefined,
    handleSortClick: () =>
      setSearchParams(
        {sort: key, sortDir: sort === key && direction === 'asc' ? 'desc' : 'asc'},
        {history: 'replace'}
      ),
  });
  const isActivityVisible = useResponsivePropValue(ACTIVITY_COLUMN_VISIBLE);
  const getStats = useClassifierListStats(isActivityVisible ? classifiers : []);
  const activityLabelSizer = getActivityLabelSizer(
    classifiers.map(classifier => getStats(classifier).data)
  );

  return (
    <div>
      <Table
        columns={CLASSIFIER_COLUMNS}
        header={
          <Table.HeaderRow>
            <Table.HeaderCell columnIndex={0} {...getSortProps('name')}>
              {t('Classifier')}
            </Table.HeaderCell>
            <Table.HeaderCell columnIndex={1} {...getSortProps('attribute')}>
              {t('Attribute')}
            </Table.HeaderCell>
            <Table.HeaderCell columnIndex={2}>
              {t('Activity (%s)', CLASSIFIER_LIST_STATS_PERIOD)}
            </Table.HeaderCell>
            <Table.HeaderCell columnIndex={3} {...getSortProps('data-type')}>
              {t('Data type')}
            </Table.HeaderCell>
          </Table.HeaderRow>
        }
      >
        {isPending ? (
          <Table.Loading />
        ) : isError ? (
          <Table.Error
            message={t('Error loading classifiers')}
            onRetry={() => refetch()}
          />
        ) : classifiers.length === 0 ? (
          <Table.Empty>
            {query ? t('No classifiers match your search.') : t('No classifiers found.')}
          </Table.Empty>
        ) : (
          classifiers.map(classifier => (
            <ClassifierRow
              key={classifier.id}
              classifier={classifier}
              stats={getStats(classifier)}
              activityLabelSizer={activityLabelSizer}
            />
          ))
        )}
      </Table>
      <Pagination {...getPaginationProps(data?.headers.Link)} />
    </div>
  );
}

export default function ClassifiersList() {
  const organization = useOrganization();
  const [{query}, setSearchParams] = useQueryStates(searchParsers);

  const handleSearch = (searchQuery: string) => {
    setSearchParams({query: searchQuery, cursor: null}, {history: 'push'});
  };

  return (
    <SentryDocumentTitle title={t('Classifiers')} orgSlug={organization.slug}>
      <TopBar.Slot
        name="breadcrumbs"
        title={{type: 'page-title', label: t('Classifiers')}}
      />
      <PageFiltersContainer>
        <Stack gap="lg" padding="xl">
          <Flex align="center" gap="lg">
            <PageFilterBar>
              <ProjectPageFilter resetParamsOnChange={['cursor']} />
            </PageFilterBar>
            <Flex flex={1} align="center" gap="md">
              <ClassifierSearch initialQuery={query} onSearch={handleSearch} />
              <CreateClassifierMenu />
            </Flex>
          </Flex>
          <ClassifiersTable />
        </Stack>
      </PageFiltersContainer>
    </SentryDocumentTitle>
  );
}

const ClassifierLink = styled(Link)`
  display: block;
  min-width: 0;
  color: ${p => p.theme.tokens.content.headings};

  &:hover {
    color: ${p => p.theme.tokens.content.headings};
    text-decoration: underline;
  }
`;
