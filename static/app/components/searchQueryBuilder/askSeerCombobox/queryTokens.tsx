import {Chip} from '@sentry/scraps/chip';
import {InfoText} from '@sentry/scraps/info';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {useSearchQueryBuilderConfig} from 'sentry/components/searchQueryBuilder/context';
import {ProvidedFormattedQuery} from 'sentry/components/searchQueryBuilder/formattedQuery';
import {parseQueryBuilderValue} from 'sentry/components/searchQueryBuilder/utils';
import {t} from 'sentry/locale';
import {isEquation, stripEquationPrefix} from 'sentry/utils/discover/fields';
import {useProjects} from 'sentry/utils/useProjects';

import {useAiQueryContext} from './aiQueryContext';
import type {QueryTokensProps} from './types';
import {
  formatDateRange,
  formatSeerAxis,
  getCrossEventFilterQuery,
  normalizeSeerDateTimeParams,
  resolveSeerProjectSelection,
} from './utils';

const MAX_PROJECT_CHIPS = 3;
const MAX_FIELD_CHIPS = 3;

export function QueryTokens(props: QueryTokensProps) {
  const normalizedDateTimeParams = normalizeSeerDateTimeParams(props);

  return <NewQueryTokens {...props} {...normalizedDateTimeParams} />;
}

function NewQueryTokens({
  groupBys,
  interval,
  query,
  sort,
  statsPeriod,
  start,
  end,
  visualizations,
  expandedProjectIds,
  crossEvents,
  extraFields,
}: QueryTokensProps) {
  const tokens: React.ReactNode[] = [];
  const {strategy} = useAiQueryContext();
  const {getFieldDefinition} = useSearchQueryBuilderConfig();
  const {projects} = useProjects();
  // Project is applied to the page-level project selector, so surface it as the
  // `Projects` chip below rather than duplicating it in the filter query.
  const {query: displayQuery, projectIds: selectedProjectIds} =
    resolveSeerProjectSelection(query ?? '', projects, expandedProjectIds);
  const parsedQuery = displayQuery
    ? parseQueryBuilderValue(displayQuery, getFieldDefinition)
    : null;
  if (displayQuery && parsedQuery?.length) {
    tokens.push(
      <Stack key="filter" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Filter')}</ExploreParamTitle>
        <Stack gap="xs" overflow="hidden">
          {parsedQuery
            .filter(({text}) => text.trim() !== '')
            .map(({text}) => (
              <Container
                as="span"
                display="block"
                width="fit-content"
                minWidth="0"
                maxWidth="100%"
                key={text}
              >
                <ProvidedFormattedQuery query={text} />
              </Container>
            ))}
        </Stack>
      </Stack>
    );
  }

  if (visualizations && visualizations.length > 0) {
    tokens.push(
      <Stack key="visualization" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Visualization')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          {visualizations.map((visualization, vIdx) =>
            visualization.yAxes.map((yAxis, axisIdx) => (
              <QueryParamChip
                key={`${vIdx}-${axisIdx}`}
                value={formatSeerAxis(yAxis, visualization.transformations)}
              />
            ))
          )}
        </Stack>
      </Stack>
    );
  }

  if (interval) {
    tokens.push(
      <Stack key="interval" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Interval')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          <QueryParamChip value={interval} />
        </Stack>
      </Stack>
    );
  }

  if (groupBys && groupBys.length > 0) {
    tokens.push(
      <Stack key="groupBy" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Group By')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          {groupBys.map((groupBy, idx) => (
            <QueryParamChip key={idx} value={groupBy} />
          ))}
        </Stack>
      </Stack>
    );
  }

  // Extra fields only land as sample-table columns, so they're meaningless
  // alongside group bys (aggregate mode) or on Issues/Metrics, whose UI has no
  // column selection to apply them to.
  const showExtraFields =
    !groupBys?.length &&
    !!extraFields?.length &&
    strategy !== 'Issues' &&
    strategy !== 'Metrics';

  if (showExtraFields) {
    const visibleFields = extraFields.slice(0, MAX_FIELD_CHIPS);

    tokens.push(
      <Stack key="fields" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Fields')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          {visibleFields.map(field => (
            <QueryParamChip key={field} value={field} />
          ))}
          {extraFields.length > MAX_FIELD_CHIPS && <QueryParamChip value="…" />}
        </Stack>
      </Stack>
    );
  }

  // Display absolute date range if start and end are provided
  if (start && end) {
    tokens.push(
      <Stack key="timeRange" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Time Range')}</ExploreParamTitle>
        <Flex as="span" wrap="wrap" gap="xs" overflow="hidden">
          <QueryParamChip value={formatDateRange(start, end, ' - ')} />
        </Flex>
      </Stack>
    );
  } else if (statsPeriod && statsPeriod.length > 0) {
    tokens.push(
      <Stack key="timeRange" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Time Range')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          <QueryParamChip value={statsPeriod} />
        </Stack>
      </Stack>
    );
  }

  if (selectedProjectIds && selectedProjectIds.length > 0) {
    const shownSlugs = selectedProjectIds
      .slice(0, MAX_PROJECT_CHIPS)
      .map(id => projects.find(project => project.id === String(id))?.slug ?? String(id));
    const overflowCount = selectedProjectIds.length - shownSlugs.length;
    tokens.push(
      <Stack key="projects" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Projects')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          {shownSlugs.map(slug => (
            <QueryParamChip key={slug} value={slug} />
          ))}
          {overflowCount > 0 ? (
            <QueryParamChip value={t('+%s more', overflowCount)} />
          ) : null}
        </Stack>
      </Stack>
    );
  }

  if (sort && sort.length > 0) {
    const descending = sort[0] === '-';
    const rawSort = descending ? sort.slice(1) : sort;
    const formattedSort = isEquation(rawSort) ? stripEquationPrefix(rawSort) : rawSort;
    tokens.push(
      <Stack key="sort" minWidth="0" maxWidth="100%">
        <ExploreParamTitle>{t('Sort')}</ExploreParamTitle>
        <Stack as="span" gap="xs" overflow="hidden">
          <QueryParamChip value={formattedSort + (descending ? ' Desc' : ' Asc')} />
        </Stack>
      </Stack>
    );
  }

  const crossEventTokens: React.ReactNode[] = [];
  crossEvents?.forEach((crossEvent, idx) => {
    const filterQuery = getCrossEventFilterQuery(crossEvent);
    const parsedCrossEvent = filterQuery
      ? parseQueryBuilderValue(filterQuery, getFieldDefinition)
      : null;

    crossEventTokens.push(
      <Stack overflow="hidden" key={`${crossEvent.type}-${idx}`}>
        <ExploreParamTitle>{t('Cross Event Filter:')}</ExploreParamTitle>
        <Flex gap="md" wrap="wrap">
          <Stack gap="xs" minWidth="0" maxWidth="100%">
            <ExploreParamTitle>{t('Dataset')}</ExploreParamTitle>
            <Container>
              <QueryParamChip value={crossEvent.type} />
            </Container>
          </Stack>
          <Stack gap="xs" minWidth="0" maxWidth="100%">
            <ExploreParamTitle>{t('Filter')}</ExploreParamTitle>
            <Stack gap="xs">
              {parsedCrossEvent
                ?.filter(({text}) => text.trim() !== '')
                .map(({text}) => (
                  <Container
                    as="span"
                    display="block"
                    width="fit-content"
                    minWidth="0"
                    maxWidth="100%"
                    key={text}
                  >
                    <ProvidedFormattedQuery query={text} />
                  </Container>
                ))}
            </Stack>
          </Stack>
        </Flex>
      </Stack>
    );
  });

  return (
    <Stack gap="xl" padding="md">
      {tokens.length > 0 ? (
        <Flex gap="xl" wrap="wrap">
          {tokens}
        </Flex>
      ) : null}
      {crossEventTokens.length > 0 ? (
        <Flex gap="xl" wrap="wrap">
          {crossEventTokens}
        </Flex>
      ) : null}
    </Stack>
  );
}

function ExploreParamTitle({children}: {children: React.ReactNode}) {
  return (
    <Flex display="inline-flex" align="center" height="24px">
      {props => (
        <Text {...props} bold size="sm" textWrap="nowrap">
          {children}
        </Text>
      )}
    </Flex>
  );
}

function QueryParamChip({value}: {value: string}) {
  return (
    <Container as="span" display="block" width="fit-content" minWidth="0" maxWidth="100%">
      <Chip.Root readonly size="sm">
        <Chip.Value ellipsis variant="primary">
          <InfoText mode="overflowOnly" title={value} variant="inherit">
            {value}
          </InfoText>
        </Chip.Value>
      </Chip.Root>
    </Container>
  );
}
