import {Fragment} from 'react';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconFire} from '@sentry/icons/fire';
import {IconWarning} from '@sentry/icons/warning';
import type {Location} from 'history';

import {Tag} from '@sentry/scraps/badge';
import {LinkButton} from '@sentry/scraps/button';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Table} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import {useResolvedTheme} from '@sentry/scraps/theme';
import {Tooltip} from '@sentry/scraps/tooltip';

import {GuideAnchor} from 'sentry/components/assistant/guideAnchor';
import {MiniBarChart} from 'sentry/components/charts/miniBarChart';
import {Count} from 'sentry/components/count';
import ProjectBadge from 'sentry/components/idBadge/projectBadge';
import {LazyRender} from 'sentry/components/lazyRender';
import {NotAvailable} from 'sentry/components/notAvailable';
import {extractSelectionParameters} from 'sentry/components/pageFilters/parse';
import {Placeholder} from 'sentry/components/placeholder';
import {t, tn} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import type {Release, ReleaseProject} from 'sentry/types/release';
import {defined} from 'sentry/utils/defined';
import {ReleasesDisplayOption} from 'sentry/views/explore/releases/list/releasesDisplayOptions';
import type {ReleasesRequestRenderProps} from 'sentry/views/explore/releases/list/releasesRequest';
import {
  findReleaseHealth,
  type ReleaseHealthRow,
} from 'sentry/views/explore/releases/sessionsV2/api';
import {
  formatRate,
  getReleaseSessionsTarget,
  RateDelta,
  RateWithDelta,
} from 'sentry/views/explore/releases/sessionsV2/common';
import {
  ADOPTION_STAGE_LABELS,
  displayCrashFreePercent,
  getReleaseNewIssuesUrl,
  getReleaseUnhandledIssuesUrl,
  isMobileRelease,
} from 'sentry/views/explore/releases/utils';
import {makeReleasesPathname} from 'sentry/views/explore/releases/utils/pathnames';

const CRASH_FREE_DANGER_THRESHOLD = 98;
const CRASH_FREE_WARNING_THRESHOLD = 99.5;

const ADOPTION_CHART_TOOLTIP = {appendToBody: true};

function getCrashFreeIcon(crashFreePercent: number) {
  if (crashFreePercent < CRASH_FREE_DANGER_THRESHOLD) {
    return <IconFire variant="danger" size="sm" />;
  }

  if (crashFreePercent < CRASH_FREE_WARNING_THRESHOLD) {
    return <IconWarning variant="warning" size="sm" />;
  }

  return <IconCheckmark variant="success" size="sm" />;
}

type Props = {
  activeDisplay: ReleasesDisplayOption;
  getHealthData: ReleasesRequestRenderProps['getHealthData'];
  index: number;
  isTopRelease: boolean;
  location: Location;
  organization: Organization;
  project: ReleaseProject;
  releaseVersion: string;
  showPlaceholders: boolean;
  showReleaseAdoptionStages: boolean;
  adoptionStages?: Release['adoptionStages'];
  healthV2?: ReleaseHealthRow[];
  isHealthV2Pending?: boolean;
  showHealthV2?: boolean;
};

/**
 * The markers and classifiers shown in a row: those whose rate moved most from
 * the previous release, or the highest rates without one.
 */
const MAX_ROW_MARKERS = 3;

function topMarkers(row: ReleaseHealthRow) {
  const previousRates = new Map<string, number | null>([
    ...(row.previous?.markers.map(m => [`m:${m.id}`, m.rate] as const) ?? []),
    ...(row.previous?.classifiers.map(c => [`c:${c.attribute}`, c.rate] as const) ?? []),
  ]);
  const rates = [
    ...row.markers.map(m => ({key: `m:${m.id}`, name: m.name, rate: m.rate})),
    ...row.classifiers.map(c => ({key: `c:${c.attribute}`, name: c.name, rate: c.rate})),
  ].filter(item => (item.rate ?? 0) > 0 || (previousRates.get(item.key) ?? 0) > 0);
  const score = (item: {key: string; rate: number | null}) => {
    const previous = previousRates.get(item.key);
    return previous === undefined || previous === null
      ? (item.rate ?? 0)
      : (item.rate ?? 0) - previous;
  };
  return rates
    .sort((a, b) => score(b) - score(a))
    .slice(0, MAX_ROW_MARKERS)
    .map(item => ({...item, previous: previousRates.get(item.key)}));
}

function HealthV2Cells({
  row,
  isPending,
  organization,
  projectId,
  releaseVersion,
}: {
  isPending: boolean;
  organization: Organization;
  projectId: number;
  releaseVersion: string;
  row: ReleaseHealthRow | undefined;
}) {
  if (isPending) {
    return (
      <Fragment>
        <Table.RowCell justify="end">
          <Placeholder width="60px" height="15px" />
        </Table.RowCell>
        <Table.RowCell>
          <Placeholder width="120px" height="15px" />
        </Table.RowCell>
      </Fragment>
    );
  }
  if (!row) {
    return (
      <Fragment>
        <Table.RowCell justify="end">
          <NotAvailable />
        </Table.RowCell>
        <Table.RowCell>
          <NotAvailable />
        </Table.RowCell>
      </Fragment>
    );
  }
  const markers = topMarkers(row);
  return (
    <Fragment>
      <Table.RowCell justify="end" data-test-id="healthy-rate-v2">
        <Stack align="end" gap="2xs">
          <Link
            to={getReleaseSessionsTarget(organization.slug, releaseVersion, {projectId})}
          >
            <Text tabular>{formatRate(row.healthyRate)}</Text>
          </Link>
          <RateDelta
            current={row.healthyRate}
            previous={row.previous?.healthyRate}
            previousRelease={row.previous?.release}
            higherIsBetter
          />
        </Stack>
      </Table.RowCell>
      <Table.RowCell data-test-id="markers-v2">
        {markers.length === 0 ? (
          <Text size="sm" variant="muted">
            {t('None flagged')}
          </Text>
        ) : (
          <Stack gap="2xs" minWidth="0">
            {markers.map(marker => (
              <Flex key={marker.key} gap="sm" align="baseline" minWidth="0">
                <Text size="sm" ellipsis>
                  {marker.name}
                </Text>
                <RateWithDelta
                  current={marker.rate}
                  previous={marker.previous}
                  previousRelease={row.previous?.release}
                  higherIsBetter={false}
                />
              </Flex>
            ))}
          </Stack>
        )}
      </Table.RowCell>
    </Fragment>
  );
}

export function ReleaseCardProjectRow({
  activeDisplay,
  adoptionStages,
  getHealthData,
  index,
  isTopRelease,
  location,
  organization,
  project,
  releaseVersion,
  showPlaceholders,
  showReleaseAdoptionStages,
  healthV2,
  isHealthV2Pending = false,
  showHealthV2 = false,
}: Props) {
  const theme = useResolvedTheme();
  const {id, newGroups} = project;

  const crashCount = getHealthData.getCrashCount(
    releaseVersion,
    id,
    ReleasesDisplayOption.SESSIONS
  );

  const crashFreeRate = getHealthData.getCrashFreeRate(releaseVersion, id, activeDisplay);
  const get24hCountByProject = getHealthData.get24hCountByProject(id, activeDisplay);
  const timeSeries = getHealthData.getTimeSeries(releaseVersion, id, activeDisplay);
  const adoption = getHealthData.getAdoption(releaseVersion, id, activeDisplay);

  const adoptionStage =
    showReleaseAdoptionStages && adoptionStages?.[project.slug]?.stage;

  const adoptionStageLabel =
    get24hCountByProject && adoptionStage && isMobileRelease(project.platform)
      ? ADOPTION_STAGE_LABELS[adoptionStage]
      : null;

  return (
    <Table.Row>
      <Table.RowCell>
        <Container minWidth="0">
          <ProjectBadge project={project} avatarSize={16} />
        </Container>
      </Table.RowCell>

      {showReleaseAdoptionStages && (
        <Table.RowCell>
          {adoptionStageLabel ? (
            <Tooltip
              aria-label={t('Release adoption')}
              title={adoptionStageLabel.tooltipTitle}
            >
              <Link
                to={{
                  pathname: makeReleasesPathname({organization, path: '/'}),
                  query: {
                    ...location.query,
                    cursor: undefined,
                    query: `release.stage:${adoptionStage}`,
                  },
                }}
              >
                <Tag variant={adoptionStageLabel.variant}>{adoptionStageLabel.name}</Tag>
              </Link>
            </Tooltip>
          ) : (
            <NotAvailable />
          )}
        </Table.RowCell>
      )}

      <Table.RowCell>
        {showPlaceholders ? (
          <Placeholder width="100px" height="15px" />
        ) : (
          <Grid
            align="center"
            columns="30px minmax(0, 1fr)"
            flex="1"
            gap="md"
            minWidth="0"
          >
            <Text tabular>{adoption ? Math.round(adoption) : '0'}%</Text>
            <LazyRender containerHeight={20}>
              <MiniBarChart
                series={timeSeries}
                height={20}
                isGroupedByDate
                showTimeInTooltip
                hideDelay={50}
                tooltip={ADOPTION_CHART_TOOLTIP}
                tooltipFormatter={(value: number) => {
                  const suffix =
                    activeDisplay === ReleasesDisplayOption.USERS
                      ? tn('user', 'users', value)
                      : tn('session', 'sessions', value);

                  return `${value.toLocaleString()} ${suffix}`;
                }}
                colors={[
                  theme.tokens.dataviz.semantic.accent,
                  theme.tokens.dataviz.semantic.other,
                ]}
              />
            </LazyRender>
          </Grid>
        )}
      </Table.RowCell>

      <Table.RowCell justify="end">
        {showPlaceholders ? (
          <Placeholder width="60px" height="15px" />
        ) : defined(crashFreeRate) ? (
          <Flex align="center" gap="md">
            {getCrashFreeIcon(crashFreeRate)}
            <Text tabular>{displayCrashFreePercent(crashFreeRate)}</Text>
          </Flex>
        ) : (
          <NotAvailable />
        )}
      </Table.RowCell>

      {showHealthV2 && (
        <HealthV2Cells
          row={findReleaseHealth(healthV2, releaseVersion, Number(id))}
          isPending={isHealthV2Pending}
          organization={organization}
          projectId={Number(id)}
          releaseVersion={releaseVersion}
        />
      )}

      <Table.RowCell justify="end">
        {showPlaceholders ? (
          <Placeholder width="30px" height="15px" />
        ) : defined(crashCount) ? (
          <Tooltip title={t('Open in Issues')}>
            <Link
              to={{
                ...getReleaseUnhandledIssuesUrl(
                  organization.slug,
                  project.id,
                  releaseVersion
                ),
                query: {
                  ...extractSelectionParameters(location.query),
                  ...getReleaseUnhandledIssuesUrl(
                    organization.slug,
                    project.id,
                    releaseVersion
                  ).query,
                },
              }}
            >
              <Count value={crashCount} />
            </Link>
          </Tooltip>
        ) : (
          <NotAvailable />
        )}
      </Table.RowCell>

      <Table.RowCell justify="end">
        <Tooltip title={t('Open in Issues')}>
          <Link
            to={{
              ...getReleaseNewIssuesUrl(organization.slug, project.id, releaseVersion),
              query: {
                ...extractSelectionParameters(location.query),
                ...getReleaseNewIssuesUrl(organization.slug, project.id, releaseVersion)
                  .query,
              },
            }}
          >
            <Count value={newGroups || 0} />
          </Link>
        </Tooltip>
      </Table.RowCell>

      <Table.RowCell justify="end">
        <GuideAnchor disabled={!isTopRelease || index !== 0} target="view_release">
          <LinkButton
            size="xs"
            to={{
              pathname: makeReleasesPathname({
                organization,
                path: `/${encodeURIComponent(releaseVersion)}/`,
              }),
              query: {
                environment: location.query.environment,
                project: project.id,
                yAxis: undefined,
              },
            }}
          >
            {t('View')}
          </LinkButton>
        </GuideAnchor>
      </Table.RowCell>
    </Table.Row>
  );
}
