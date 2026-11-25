import type {ReactNode} from 'react';
import {Fragment, useCallback, useEffect, useMemo, useState} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {IconChevron} from '@sentry/icons/chevron';
import {IconEllipsis} from '@sentry/icons/ellipsis';
import {IconWarning} from '@sentry/icons/warning';
import {useQuery} from '@tanstack/react-query';
import omit from 'lodash/omit';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import type {SelectOption} from '@sentry/scraps/compactSelect';
import type {MenuItemProps} from '@sentry/scraps/dropdownMenu';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Pagination} from '@sentry/scraps/pagination';
import {Tooltip} from '@sentry/scraps/tooltip';

import ChartZoom from 'sentry/components/charts/chartZoom';
import {LineChart} from 'sentry/components/charts/lineChart';
import {Count} from 'sentry/components/count';
import {EmptyStateWarning} from 'sentry/components/emptyStateWarning';
import {IdBadge} from 'sentry/components/idBadge';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {PerformanceDuration} from 'sentry/components/performanceDuration';
import {ScoreBar} from 'sentry/components/scoreBar';
import {TextOverflow} from 'sentry/components/textOverflow';
import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import type {Series} from 'sentry/types/echarts';
import {trackAnalytics} from 'sentry/utils/analytics';
import {selectJsonWithHeaders} from 'sentry/utils/api/apiOptions';
import {defined} from 'sentry/utils/defined';
import {axisLabelFormatter, tooltipFormatter} from 'sentry/utils/discover/charts';
import {getShortEventId} from 'sentry/utils/events';
import {getPaginationProps} from 'sentry/utils/pagination';
import {Frame} from 'sentry/utils/profiling/frame';
import type {EventsResultsDataRow} from 'sentry/utils/profiling/hooks/types';
import {
  useProfileFunctions,
  useProfileFunctionsOptions,
} from 'sentry/utils/profiling/hooks/useProfileFunctions';
import {useProfileTopEventsStats} from 'sentry/utils/profiling/hooks/useProfileTopEventsStats';
import {generateProfileRouteFromProfileReference} from 'sentry/utils/profiling/routes';
import {decodeScalar} from 'sentry/utils/queryString';
import {useLocation} from 'sentry/utils/useLocation';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import type {DataState} from 'sentry/views/explore/profiling/useLandingAnalytics';
import {getProfileTargetId} from 'sentry/views/explore/profiling/utils';

import {MAX_FUNCTIONS} from './constants';
import {
  Accordion,
  AccordionItem,
  HeaderContainer,
  HeaderTitleLegend,
  StatusContainer,
  Subtitle,
  WidgetContainer,
} from './styles';

const DEFAULT_CURSOR_NAME = 'slowFnCursor';

type BreakdownFunction = 'avg()' | 'p50()' | 'p75()' | 'p95()' | 'p99()';
type ChartFunctions<F extends BreakdownFunction> = F | 'all_examples()';
type SortOption = 'sum()' | 'avg()' | 'p50()' | 'p75()' | 'p95()' | 'p99()';

const DEFAULT_SORTING_OPTION: SortOption = 'sum()';

interface SlowestFunctionsWidgetProps<F extends BreakdownFunction> {
  breakdownFunction: F;
  cursorName?: string;
  header?: ReactNode;
  onDataState?: (dataState: DataState) => void;
  userQuery?: string;
  widgetHeight?: string;
}

export function SlowestFunctionsWidget<F extends BreakdownFunction>({
  breakdownFunction,
  cursorName = DEFAULT_CURSOR_NAME,
  header,
  userQuery,
  widgetHeight,
  onDataState,
}: SlowestFunctionsWidgetProps<F>) {
  const navigate = useNavigate();
  const location = useLocation();
  const organization = useOrganization();

  const [sortFunction, setSortFunction] = useState<SortOption>(DEFAULT_SORTING_OPTION);

  // strip the parenthesis to stay consistent in analytics
  const analyticsSource = breakdownFunction.slice(0, -2);

  const [expandedIndex, setExpandedIndex] = useState(0);

  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setSortFunction(DEFAULT_SORTING_OPTION);
    setExpandedIndex(0);
  }, [
    setSortFunction,
    setExpandedIndex,
    // we want to reset the sorting option and expanded index to the default
    // every time the breakdown function changes.
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
    breakdownFunction,
  ]);

  const slowFnCursor = useMemo(
    () => decodeScalar(location.query[cursorName]),
    [cursorName, location.query]
  );

  const handleCursor = useCallback(
    (cursor: string | undefined) => {
      const {pathname, query} = location;
      navigate({
        pathname,
        query: {...query, [cursorName]: cursor},
      });
    },
    [cursorName, location, navigate]
  );

  const paginationAnalyticsEvent = (direction: string) => {
    trackAnalytics('profiling_views.landing.widget.pagination', {
      organization,
      direction,
      source: analyticsSource,
    });
  };

  const functionsQueryOptions = useProfileFunctionsOptions<FunctionsField>({
    fields: functionsFields.includes(sortFunction as any)
      ? functionsFields
      : [...functionsFields, sortFunction],
    referrer: 'api.profiling.suspect-functions.list',
    sort: {
      key: sortFunction,
      order: 'desc',
    },
    query: userQuery,
    limit: MAX_FUNCTIONS,
    cursor: slowFnCursor,
  });
  const functionsQuery = useQuery({
    ...functionsQueryOptions,
    select: selectJsonWithHeaders,
    refetchOnWindowFocus: false,
    retry: false,
  });

  const functionsData = functionsQuery.data?.json?.data || [];

  const hasFunctions = (functionsData.length || 0) > 0;

  // make sure to query for the projects from the top functions
  const projects = functionsQuery.isFetched
    ? [
        ...new Set(
          (functionsQuery.data?.json?.data ?? []).map(
            func => func['project.id'] as number
          )
        ),
      ]
    : [];

  const totalsQuery = useProfileFunctions<TotalsField>({
    fields: totalsFields,
    referrer: 'api.profiling.suspect-functions.totals',
    sort: {
      key: 'sum()',
      order: 'desc',
    },
    query: userQuery,
    limit: MAX_FUNCTIONS,
    projects,
    enabled: functionsQuery.isFetched && hasFunctions,
  });

  const isLoading = functionsQuery.isPending || (hasFunctions && totalsQuery.isPending);
  const isError = functionsQuery.isError || totalsQuery.isError;

  const functionStats = useProfileTopEventsStats({
    dataset: 'profileFunctions',
    fields: ['fingerprint', 'all_examples()', breakdownFunction],
    query: functionsData.map(f => `fingerprint:${f.fingerprint}`).join(' OR '),
    referrer: 'api.profiling.suspect-functions.stats',
    yAxes: ['all_examples()', breakdownFunction],
    projects,
    others: false,
    topEvents: functionsData.length,
    enabled: totalsQuery.isFetched && hasFunctions,
  });

  useEffect(() => {
    if (onDataState) {
      if (isLoading) {
        onDataState('loading');
      } else if (isError) {
        onDataState('errored');
      } else if (hasFunctions) {
        onDataState('populated');
      } else {
        onDataState('empty');
      }
    }
  }, [onDataState, hasFunctions, isLoading, isError]);

  return (
    <WidgetContainer height={widgetHeight}>
      <HeaderContainer>
        {header ?? <HeaderTitleLegend>{t('Slowest Functions')}</HeaderTitleLegend>}
        <Subtitle>
          <Flex gap="xs" align="center">
            {tct('Slowest functions sorted by [sorting].', {
              sorting: (
                <StyledCompactSelect
                  value={sortFunction}
                  options={WIDGET_SORTING_OPTIONS}
                  onChange={option => {
                    setSortFunction(option.value as SortOption);
                    setExpandedIndex(0);
                    const newQuery = omit(location.query, [cursorName]);
                    navigate(
                      {
                        pathname: location.pathname,
                        query: newQuery,
                      },
                      {replace: true}
                    );
                  }}
                  trigger={triggerProps => (
                    <OverlayTrigger.Button
                      {...triggerProps}
                      variant="transparent"
                      size="zero"
                    />
                  )}
                  offset={4}
                />
              ),
            })}
          </Flex>
        </Subtitle>
        <StyledPagination
          {...getPaginationProps(functionsQuery.data?.headers.Link ?? null)}
          size="xs"
          onCursor={handleCursor}
          onPageChange={(_cursor, delta) =>
            paginationAnalyticsEvent(delta === -1 ? 'Previous' : 'Next')
          }
        />
      </HeaderContainer>
      <Stack flex="1 1 auto" justify="center">
        {isLoading && (
          <StatusContainer>
            <LoadingIndicator />
          </StatusContainer>
        )}
        {isError && (
          <StatusContainer>
            <IconWarning data-test-id="error-indicator" variant="muted" size="lg" />
          </StatusContainer>
        )}
        {!isError && !isLoading && !hasFunctions && (
          <EmptyStateWarning>
            <p>{t('No functions found')}</p>
          </EmptyStateWarning>
        )}
        {hasFunctions && totalsQuery.isFetched && (
          <Accordion>
            {functionsData.map((f, i, l) => {
              const projectEntry = totalsQuery.data?.data?.find(
                row => row['project.id'] === f['project.id']
              );
              const projectTotalDuration = projectEntry?.['sum()'] ?? f['sum()'];

              return (
                <SlowestFunctionEntry
                  key={`${f['project.id']}-${f.package}-${f.function}`}
                  analyticsSource={analyticsSource}
                  breakdownFunction={breakdownFunction}
                  isExpanded={i === expandedIndex}
                  setExpanded={() => {
                    trackAnalytics('profiling_views.landing.widget.function_change', {
                      organization,
                      source: analyticsSource,
                    });
                    const nextIndex = expandedIndex === i ? (i + 1) % l.length : i;
                    setExpandedIndex(nextIndex);
                  }}
                  func={f}
                  stats={functionStats}
                  totalDuration={projectTotalDuration as number}
                  query={userQuery ?? ''}
                />
              );
            })}
          </Accordion>
        )}
      </Stack>
    </WidgetContainer>
  );
}

interface SlowestFunctionEntryProps<F extends BreakdownFunction> {
  analyticsSource: string;
  breakdownFunction: BreakdownFunction;
  func: EventsResultsDataRow<FunctionsField>;
  isExpanded: boolean;
  query: string;
  setExpanded: () => void;
  totalDuration: number;
  stats?: ReturnType<typeof useProfileTopEventsStats<ChartFunctions<F>>>;
}

const BARS = 10;

function SlowestFunctionEntry<F extends BreakdownFunction>({
  analyticsSource,
  breakdownFunction,
  func,
  isExpanded,
  setExpanded,
  stats,
  totalDuration,
}: SlowestFunctionEntryProps<F>) {
  const theme = useTheme();
  const organization = useOrganization();
  const {projects} = useProjects();
  const project = projects.find(p => p.id === String(func['project.id']));

  const score = Math.ceil((((func['sum()'] as number) ?? 0) / totalDuration) * BARS);
  const colors = theme.chart.getColorPalette(0);
  const palette = Array.from<[string]>({length: BARS}).fill([colors[0]]);

  const frame = useMemo(() => {
    const module = qualifiedJavaFrameModule(func);
    return new Frame(
      {
        key: 0,
        name: func.function as string,
        package: func.package as string,
        module,
        platform: module ? 'java' : undefined,
      },
      // Ensures that the frame runs through the normalization code path
      project?.platform && /node|javascript/.test(project.platform)
        ? project.platform
        : undefined,
      'aggregate'
    );
  }, [func, project]);

  const examples: MenuItemProps[] = useMemo(() => {
    const rawExamples = stats?.data?.data?.find(
      s => s.axis === 'all_examples()' && s.label === String(func.fingerprint)
    );

    if (!defined(rawExamples?.values)) {
      return [];
    }

    const timestamps = stats?.data?.timestamps ?? [];

    return rawExamples.values
      .map(values => (Array.isArray(values) ? values : []))
      .flatMap((example, i) => {
        const timestamp = (
          <TimeSince
            unitStyle="extraShort"
            date={timestamps[i]! * 1000}
            tooltipShowSeconds
          />
        );
        return example.slice(0, 1).map(profileRef => {
          const targetId = getProfileTargetId(profileRef);
          return {
            key: targetId,
            label: (
              <Flex justify="between" width="150px">
                {getShortEventId(targetId)}
                {timestamp}
              </Flex>
            ),
            textValue: targetId,
            to: generateProfileRouteFromProfileReference({
              organization,
              projectSlug: project?.slug || '',
              reference: profileRef,
              frameName: frame.name,
              framePackage: frame.package,
            }),
          };
        });
      })
      .reverse();
  }, [func, stats, organization, project, frame]);

  return (
    <Fragment>
      <AccordionItem>
        <Button
          icon={<IconChevron size="xs" direction={isExpanded ? 'up' : 'down'} />}
          aria-label={t('Expand')}
          aria-expanded={isExpanded}
          size="zero"
          variant="transparent"
          onClick={setExpanded}
        />
        {project && (
          <Tooltip title={project.slug}>
            <IdBadge project={project} avatarSize={16} hideName />
          </Tooltip>
        )}
        <FunctionName>
          <Tooltip title={frame.package}>{frame.name}</Tooltip>
        </FunctionName>
        <Tooltip
          title={tct('Appeared [count] times for a total time spent of [totalSelfTime]', {
            count: <Count value={func['count()'] as number} />,
            totalSelfTime: (
              <PerformanceDuration nanoseconds={func['sum()'] as number} abbreviation />
            ),
          })}
        >
          <ScoreBar
            score={score}
            // @ts-expect-error -- TODO: resolve this types mismatch
            palette={palette}
            size={20}
            radius={0}
          />
        </Tooltip>
        <DropdownMenu
          position="bottom-end"
          trigger={triggerProps => (
            <OverlayTrigger.IconButton
              {...triggerProps}
              icon={<IconEllipsis size="xs" />}
              variant="transparent"
              size="xs"
              aria-label={t('Example Profiles')}
            />
          )}
          onOpenChange={isOpen => {
            if (isOpen) {
              trackAnalytics('profiling_views.landing.widget.open_list', {
                organization,
                source: analyticsSource,
              });
            }
          }}
          items={examples}
          menuTitle={t('Example Profiles')}
          maxHeight={300}
        />
      </AccordionItem>
      {isExpanded && (
        <Stack flex="1 1 auto" justify="center">
          <FunctionChart
            func={func}
            breakdownFunction={breakdownFunction}
            stats={stats}
          />
        </Stack>
      )}
    </Fragment>
  );
}

interface FunctionChartProps<F extends BreakdownFunction> {
  breakdownFunction: F;
  func: EventsResultsDataRow<FunctionsField>;
  stats?: ReturnType<typeof useProfileTopEventsStats<string>>;
}

function FunctionChart<F extends BreakdownFunction>({
  breakdownFunction,
  func,
  stats,
}: FunctionChartProps<F>) {
  const {selection} = usePageFilters();
  const theme = useTheme();

  const series: Series[] = useMemo(() => {
    const timestamps = stats?.data?.timestamps ?? [];
    const rawData = stats?.data?.data?.find(
      s => s.axis === breakdownFunction && s.label === String(func.fingerprint)
    );

    if (!defined(rawData?.values)) {
      return [];
    }

    return [
      {
        data: timestamps.map((timestamp, i) => {
          return {
            name: timestamp * 1000,
            value: rawData.values[i]!,
          };
        }),
        seriesName: breakdownFunction,
      },
    ];
  }, [breakdownFunction, func, stats]);

  const chartOptions = useMemo(() => {
    return {
      height: 150,
      grid: {
        top: '10px',
        bottom: '10px',
        left: '10px',
        right: '10px',
      },
      yAxis: {
        axisLabel: {
          color: theme.tokens.content.secondary,
          formatter: (value: number) => axisLabelFormatter(value, 'duration'),
        },
      },
      xAxis: {
        type: 'time' as const,
      },
      tooltip: {
        valueFormatter: (value: number) => tooltipFormatter(value, 'duration'),
      },
    };
  }, [theme.tokens.content.secondary]);

  if (stats?.isPending) {
    return (
      <StatusContainer>
        <LoadingIndicator />
      </StatusContainer>
    );
  }

  if (stats?.isError) {
    return (
      <StatusContainer>
        <IconWarning data-test-id="error-indicator" variant="muted" size="lg" />
      </StatusContainer>
    );
  }

  return (
    <ChartZoom {...selection.datetime}>
      {zoomRenderProps => (
        <LineChart
          data-test-id="function-chart"
          {...zoomRenderProps}
          {...chartOptions}
          series={series}
        />
      )}
    </ChartZoom>
  );
}

const functionsFields = [
  'project.id',
  'fingerprint',
  'package',
  'function',
  'platform.name',
  'count()',
  'sum()',
] as const;

type FunctionsField = (typeof functionsFields)[number] | SortOption;

// For java frames from continuous profiles, `function` is the bare method
// name and `package` the fully qualified class name. Passing the class name
// as the frame module lets the Frame model qualify the display name.
// Legacy android profiles already ship fully qualified function names and
// native frames carry a binary name (no dots) as package - both are skipped.
function qualifiedJavaFrameModule(
  func: EventsResultsDataRow<FunctionsField>
): string | undefined {
  const platform = String(func['platform.name'] ?? '');
  if (platform !== 'android' && platform !== 'java' && !platform.startsWith('java-')) {
    return undefined;
  }

  const pkg = func.package;
  const fn = func.function;
  if (typeof pkg !== 'string' || typeof fn !== 'string' || !pkg.includes('.')) {
    return undefined;
  }

  if (fn === pkg || fn.startsWith(`${pkg}.`)) {
    return undefined;
  }

  return pkg;
}

const totalsFields = ['project.id', 'sum()'] as const;

type TotalsField = (typeof totalsFields)[number];

const WIDGET_SORTING_OPTIONS: Array<SelectOption<SortOption>> = [
  {
    label: t('total self time spent'),
    value: 'sum()' as const,
  },
  {
    label: t('average self time spent'),
    value: 'avg()' as const,
  },
  {
    label: t('p50 self time spent'),
    value: 'p50()' as const,
  },
  {
    label: t('p75 self time spent'),
    value: 'p75()' as const,
  },
  {
    label: t('p95 self time spent'),
    value: 'p95()' as const,
  },
  {
    label: t('p99 self time spent'),
    value: 'p99()' as const,
  },
];

const StyledPagination = styled(Pagination)`
  margin: 0;
`;

const FunctionName = styled(TextOverflow)`
  flex: 1 1 auto;
`;

const StyledCompactSelect = styled(CompactSelect)`
  > button {
    border: None;
    padding: 0;
  }
`;
