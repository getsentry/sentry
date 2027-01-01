import styled from '@emotion/styled';
import {IconWarning} from '@sentry/icons/warning';

import {Tag} from '@sentry/scraps/badge';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import {ErrorPanel} from 'sentry/components/charts/errorPanel';
import type {LineChartProps} from 'sentry/components/charts/lineChart';
import {LineChart} from 'sentry/components/charts/lineChart';
import {TransitionChart} from 'sentry/components/charts/transitionChart';
import {TransparentLoadingMask} from 'sentry/components/charts/transparentLoadingMask';
import {useChartZoom} from 'sentry/components/charts/useChartZoom';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {NotAvailable} from 'sentry/components/notAvailable';
import * as SidebarSection from 'sentry/components/sidebarSection';
import {t, tct} from 'sentry/locale';
import type {SessionApiResponse} from 'sentry/types/organization';
import {SessionFieldWithOperation} from 'sentry/types/organization';
import type {ReleaseProject, ReleaseWithHealth} from 'sentry/types/release';
import {getUtcToLocalDateObject} from 'sentry/utils/dates';
import {formatAbbreviatedNumber} from 'sentry/utils/formatters';
import {getAdoptionSeries, getCount, getCountAtIndex} from 'sentry/utils/sessions';
import {useLocation} from 'sentry/utils/useLocation';
import {
  generateReleaseMarkLines,
  releaseMarkLinesLabels,
  useReleasePageDateZoom,
} from 'sentry/views/explore/releases/detail/utils';
import {
  getReleaseBounds,
  getReleaseParams,
  isMobileRelease,
} from 'sentry/views/explore/releases/utils';
import {ADOPTION_STAGE_LABELS} from 'sentry/views/explore/releases/utils/adoptionStageLabels';

const sessionsAxisIndex = 0;
const usersAxisIndex = 1;
const zoomXAxisIndex = [sessionsAxisIndex, usersAxisIndex];
const axisIndexToSessionsField = {
  [sessionsAxisIndex]: SessionFieldWithOperation.SESSIONS,
  [usersAxisIndex]: SessionFieldWithOperation.USERS,
};

type Props = {
  allSessions: SessionApiResponse | null;
  environment: string[];
  errored: boolean;
  loading: boolean;
  project: ReleaseProject;
  release: ReleaseWithHealth;
  releaseSessions: SessionApiResponse | null;
  reloading: boolean;
};

export function ReleaseAdoption({
  release,
  project,
  environment,
  releaseSessions,
  allSessions,
  loading,
  reloading,
  errored,
}: Props) {
  const location = useLocation();
  const theme = useResolvedTheme();
  const handlePageDateZoom = useReleasePageDateZoom();
  const zoomRenderProps = useChartZoom({
    onZoom: handlePageDateZoom,
    xAxisIndex: zoomXAxisIndex,
  });

  const hasUsers = !!getCount(releaseSessions?.groups, SessionFieldWithOperation.USERS);

  function getSeries() {
    if (!releaseSessions) {
      return [];
    }

    const sessionSeriesData = getAdoptionSeries(
      releaseSessions.groups,
      allSessions?.groups,
      releaseSessions.intervals,
      SessionFieldWithOperation.SESSIONS
    );
    // echarts doesn't seem to like displaying marklines when there's only one data point.
    // Usually, there is one data point because there is very little sessions data.
    const hasMultipleDataPoints = sessionSeriesData.length > 1;
    const series = [
      ...(hasMultipleDataPoints
        ? generateReleaseMarkLines(release, project, theme, location, {
            hideLabel: true,
            axisIndex: sessionsAxisIndex,
          })
        : []),
      {
        seriesName: t('Sessions'),
        connectNulls: true,
        yAxisIndex: sessionsAxisIndex,
        xAxisIndex: sessionsAxisIndex,
        data: sessionSeriesData,
      },
    ];

    if (hasUsers) {
      const usersSeriesData = getAdoptionSeries(
        releaseSessions.groups,
        allSessions?.groups,
        releaseSessions.intervals,
        SessionFieldWithOperation.USERS
      );
      // See note re: sessions about why we need to check for a single data point.
      const hasMultipleDataPointsUsers = usersSeriesData.length > 1;
      const usersMarkLines = hasMultipleDataPointsUsers
        ? generateReleaseMarkLines(release, project, theme, location, {
            hideLabel: true,
            axisIndex: usersAxisIndex,
          })
        : [];

      series.push(...usersMarkLines);
      series.push({
        seriesName: t('Users'),
        connectNulls: true,
        yAxisIndex: usersAxisIndex,
        xAxisIndex: usersAxisIndex,
        data: usersSeriesData,
      });
    }

    return series;
  }

  const colors = theme.chart.getColorPalette(2);

  const axisLineConfig = {
    scale: true,
    axisLine: {show: false},
    axisTick: {show: false},
    splitLine: {show: false},
    max: 100,
    axisLabel: {
      formatter: (value: number) => `${value}%`,
      color: theme.tokens.content.secondary,
    },
  };

  const chartOptions: Omit<LineChartProps, 'series' | 'ref'> = {
    height: hasUsers ? 280 : 140,
    grid: [
      {top: '40px', left: '10px', right: '10px', height: '100px'},
      {top: '180px', left: '10px', right: '10px', height: '100px'},
    ],
    axisPointer: {
      // Link each x-axis together.
      link: [{xAxisIndex: [sessionsAxisIndex, usersAxisIndex]}],
    },
    xAxes: Array.from(Array.from({length: 2})).map((_i, index) => ({
      gridIndex: index,
      type: 'time' as const,
      show: false,
    })),
    yAxes: [
      {gridIndex: sessionsAxisIndex, ...axisLineConfig},
      {gridIndex: usersAxisIndex, ...axisLineConfig},
    ],
    // utc: utc === 'true', //TODO(release-comparison)
    isGroupedByDate: true,
    showTimeInTooltip: true,
    colors: [colors[0], colors[1]] as string[],
    tooltip: {
      trigger: 'axis' as const,
      truncate: 80,
      valueFormatter: (value, label, seriesParams: any) => {
        const {axisIndex, dataIndex} = seriesParams || {};
        const absoluteCount = getCountAtIndex(
          releaseSessions?.groups,
          axisIndexToSessionsField[
            (axisIndex ?? 0) as keyof typeof axisIndexToSessionsField
          ],
          dataIndex ?? 0
        );

        return label && Object.values(releaseMarkLinesLabels).includes(label)
          ? ''
          : `<span>${formatAbbreviatedNumber(absoluteCount)} <span style="color: ${
              theme.tokens.content.primary
            };margin-left: 4px">${value}%</span></span>`;
      },
      filter: (_, seriesParam: any) => {
        const {seriesName, axisIndex} = seriesParam;
        // do not display tooltips for "Users Adopted" marklines
        if (
          axisIndex === usersAxisIndex &&
          Object.values(releaseMarkLinesLabels).includes(seriesName)
        ) {
          return false;
        }
        return true;
      },
    },
  };

  const {
    statsPeriod: period,
    start,
    end,
    utc,
  } = getReleaseParams({location, releaseBounds: getReleaseBounds(release)});

  const adoptionStage = release.adoptionStages?.[project.slug]?.stage;
  const adoptionStageLabel = adoptionStage ? ADOPTION_STAGE_LABELS[adoptionStage] : null;
  const multipleEnvironments = environment.length === 0 || environment.length > 1;

  return (
    <div>
      {isMobileRelease(project.platform) && (
        <SidebarSection.Wrap>
          <SidebarSection.Title>
            {t('Adoption Stage')}
            {multipleEnvironments && (
              <InfoTip
                position="top"
                title={t(
                  'See if a release has low adoption, been adopted by users, or replaced by another release. Select an environment above to view the stage this release is in.'
                )}
                size="sm"
              />
            )}
          </SidebarSection.Title>
          <SidebarSection.Content>
            {adoptionStageLabel && !multipleEnvironments ? (
              <div>
                <Tooltip
                  aria-label={t('Release adoption')}
                  title={adoptionStageLabel.tooltipTitle}
                >
                  <Tag variant={adoptionStageLabel.variant}>
                    {adoptionStageLabel.name}
                  </Tag>
                </Tooltip>
                <AdoptionEnvironment>
                  {tct('in [environment]', {environment})}
                </AdoptionEnvironment>
              </div>
            ) : (
              <Flex align="center">
                <NotAvailable />
              </Flex>
            )}
          </SidebarSection.Content>
        </SidebarSection.Wrap>
      )}
      <SidebarSection.Wrap>
        <Container position="relative">
          <ErrorBoundary mini>
            {!loading && (
              <ChartLabel top="0px">
                <SidebarSection.Title>
                  {t('Sessions Adopted')}
                  <Container as="span" marginLeft="xs">
                    <InfoTip
                      position="top"
                      title={t(
                        'Adoption compares the sessions of a release with the total sessions for this project.'
                      )}
                      size="sm"
                    />
                  </Container>
                </SidebarSection.Title>
              </ChartLabel>
            )}

            {!loading && hasUsers && (
              <ChartLabel top="140px">
                <SidebarSection.Title>
                  {t('Users Adopted')}
                  <Container as="span" marginLeft="xs">
                    <InfoTip
                      position="top"
                      title={t(
                        'Adoption compares the users of a release with the total users for this project.'
                      )}
                      size="sm"
                    />
                  </Container>
                </SidebarSection.Title>
              </ChartLabel>
            )}

            {errored ? (
              <ErrorPanel height="280px">
                <IconWarning variant="muted" size="lg" />
              </ErrorPanel>
            ) : (
              <TransitionChart loading={loading} reloading={reloading} height="280px">
                <TransparentLoadingMask visible={reloading} />
                <LineChart
                  {...chartOptions}
                  {...zoomRenderProps}
                  period={period ?? undefined}
                  utc={utc === 'true'}
                  start={start ? getUtcToLocalDateObject(start) : undefined}
                  end={end ? getUtcToLocalDateObject(end) : undefined}
                  showTimeInTooltip
                  series={getSeries()}
                  transformSinglePointToLine
                />
              </TransitionChart>
            )}
          </ErrorBoundary>
        </Container>
      </SidebarSection.Wrap>
    </div>
  );
}

const ChartLabel = styled('div')<{top: string}>`
  position: absolute;
  top: ${p => p.top};
  z-index: 1;
  left: 0;
  right: 0;
`;

const AdoptionEnvironment = styled('span')`
  color: ${p => p.theme.tokens.content.primary};
  margin-left: ${p => p.theme.space.xs};
  font-size: ${p => p.theme.font.size.sm};
`;
