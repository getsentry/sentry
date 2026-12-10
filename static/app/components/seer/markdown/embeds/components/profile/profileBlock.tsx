import {useMemo, useState, type ReactNode} from 'react';
import {IconProfiling} from '@sentry/icons/profiling';
import {useQuery} from '@tanstack/react-query';

import {DateTime} from '@sentry/scraps/dateTime';
import {Container, Flex, Grid, Stack} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Text} from '@sentry/scraps/text';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {FlamegraphPreview} from 'sentry/components/profiling/flamegraph/flamegraphPreview';
import {SeerEmbedBlock} from 'sentry/components/seer/markdown/embeds/components/seerEmbedBlock';
import type {EmbedOutput} from 'sentry/components/seer/markdown/embeds/utils';
import {Version} from 'sentry/components/version';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getShortEventId} from 'sentry/utils/events';
import type {CanvasView} from 'sentry/utils/profiling/canvasView';
import {Flamegraph as FlamegraphModel} from 'sentry/utils/profiling/flamegraph';
import {FlamegraphThemeProvider} from 'sentry/utils/profiling/flamegraph/flamegraphThemeProvider';
import {
  isSchema,
  isSentryContinuousProfileChunk,
  isSentrySampledProfile,
} from 'sentry/utils/profiling/guards/profile';
import {importProfile} from 'sentry/utils/profiling/profile/importProfile';
import {generateProfileFlamechartRoute} from 'sentry/utils/profiling/routes';
import {Rect} from 'sentry/utils/profiling/speedscope';
import {formatTo} from 'sentry/utils/profiling/units/units';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';

/**
 * The flamechart canvas is absolutely positioned at 100%/100%, so the element
 * wrapping it has to be `position: relative` with an explicit pixel height or
 * nothing is painted.
 */
const PREVIEW_HEIGHT = '200px';

type ViewMode = 'aggregated' | 'timeline';

/**
 * The import type and the sort are one choice, not two: `Flamegraph` throws
 * `TypeError: Flamegraph does not support call order sorting` when a profile
 * imported as 'flamegraph' is sorted by call order. Deriving them from a single
 * table keeps the pair honest.
 *
 * `sort` doubles as the `sorting` param on the deep link -- `fov` is a rect in
 * the sorted tree's coordinate space, so opening the full view under a different
 * sort would land the viewport on unrelated frames, and the flamegraph page
 * defaults to 'call order' rather than the preview's default.
 */
const VIEW_MODES: Record<
  ViewMode,
  {importType: 'flamechart' | 'flamegraph'; sort: FlamegraphModel['sort']}
> = {
  aggregated: {importType: 'flamegraph', sort: 'left heavy'},
  timeline: {importType: 'flamechart', sort: 'call order'},
};

function profileApiOptions({
  organizationSlug,
  profileId,
  projectSlug,
}: {
  organizationSlug: string;
  profileId: string;
  projectSlug: string;
}) {
  return apiOptions.as<Profiling.ProfileInput>()(
    '/projects/$organizationIdOrSlug/$projectIdOrSlug/profiling/profiles/$profileId/',
    {
      path: {
        organizationIdOrSlug: organizationSlug,
        projectIdOrSlug: projectSlug,
        profileId,
      },
      staleTime: 60_000,
    }
  );
}

interface ProfileMetadata {
  device: string | undefined;
  environment: string | undefined;
  os: string | undefined;
  receivedAt: string | undefined;
  release: string | undefined;
  transactionName: string | undefined;
}

function joinDefined(parts: Array<string | undefined>): string | undefined {
  const joined = parts.filter(Boolean).join(' ');
  return joined || undefined;
}

/**
 * Everything the metadata strip shows comes out of the single profile payload
 * we already fetched -- deliberately no `useProfileEvents`/`useProfileFunctions`,
 * which resolve their scope from the host page's filters rather than this profile.
 */
function getProfileMetadata(input: Profiling.ProfileInput): ProfileMetadata | null {
  if (isSentryContinuousProfileChunk(input)) {
    // A continuous chunk is addressed by profiler id + time range, which this
    // embed's schema does not carry. Nothing reliable to show.
    return null;
  }

  if (isSchema(input)) {
    const {metadata} = input;
    return {
      device: joinDefined([metadata.deviceModel, metadata.deviceClassification]),
      environment: metadata.environment,
      os: joinDefined([metadata.deviceOSName, metadata.deviceOSVersion]),
      receivedAt: metadata.timestamp ?? metadata.received,
      release: metadata.release?.version,
      transactionName: metadata.transactionName,
    };
  }

  if (isSentrySampledProfile(input)) {
    return {
      device: joinDefined([input.device?.manufacturer, input.device?.model]),
      environment: input.environment,
      os: joinDefined([input.os?.name, input.os?.version]),
      receivedAt: input.timestamp ?? input.received,
      release: input.release?.version,
      transactionName: input.transaction?.name,
    };
  }

  return null;
}

function MetadataItem({label, children}: {children: ReactNode; label: string}) {
  return (
    <Stack gap="xs" minWidth="0">
      <Text bold size="xs" uppercase variant="muted">
        {label}
      </Text>
      <Text ellipsis>{children}</Text>
    </Stack>
  );
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function ProfileBlock({projectSlug, profileId}: EmbedOutput<'profile'>) {
  const organization = useOrganization();
  // Local to the embed on purpose: toggling the view must not touch the host
  // conversation's URL or history.
  const [viewMode, setViewMode] = useState<ViewMode>('aggregated');
  const [canvasView, setCanvasView] = useState<CanvasView<FlamegraphModel> | null>(null);

  const {data, isError, isPending} = useQuery({
    ...profileApiOptions({organizationSlug: organization.slug, projectSlug, profileId}),
    retry: false,
  });

  const metadata = useMemo(() => (data ? getProfileMetadata(data) : null), [data]);

  // `importProfile` is real CPU work over the whole payload, so keep it memoized.
  // Importing and sorting happen together so the two halves of the view mode can
  // never come from different renders, and so a payload that either step rejects
  // degrades to the metadata strip instead of throwing out of the embed and
  // taking the surrounding conversation with it.
  const chart = useMemo(() => {
    if (!data || isSentryContinuousProfileChunk(data)) {
      return null;
    }

    const {importType, sort} = VIEW_MODES[viewMode];

    try {
      const group = importProfile(
        data,
        isSchema(data) ? data.metadata.traceID : '',
        null,
        importType
      );
      const profile = group.profiles[group.activeProfileIndex] ?? group.profiles[0];

      if (!profile) {
        return null;
      }

      return {
        flamegraph: new FlamegraphModel(profile, {sort}),
        duration: profile.duration,
        threadCount: group.profiles.length,
      };
    } catch {
      return null;
    }
  }, [data, viewMode]);

  const flamegraph = chart?.flamegraph ?? null;

  // A string, not the `LocationDescriptor` the route builder returns: the
  // header link renders through `ResourceLink`, which parses the href to decide
  // whether it is internal.
  const target = useMemo(() => {
    // Deep link to the same viewport the preview is showing.
    const query = canvasView?.configView
      ? {
          fov: Rect.encode(canvasView.configView),
          view: 'top down',
          sorting: VIEW_MODES[viewMode].sort,
        }
      : undefined;

    return qs.stringifyUrl({
      url: normalizeUrl(
        generateProfileFlamechartRoute({organization, projectSlug, profileId})
      ),
      query,
    });
  }, [canvasView, organization, profileId, projectSlug, viewMode]);

  return (
    <SeerEmbedBlock
      gap="lg"
      // `target` rather than the inline link's plain flamechart route: it
      // carries the view mode the reader picked above, so the full page opens
      // on what the preview is showing.
      href={target}
      icon={IconProfiling}
      linkLabel={t('View Profile')}
      testId="seer-profile-embed"
      title={t('Profile %s', getShortEventId(profileId))}
    >
      {isPending ? (
        <Flex align="center" height={PREVIEW_HEIGHT} justify="center">
          <LoadingIndicator />
        </Flex>
      ) : isError || !data ? (
        <Text variant="muted">{t('Unable to load profile details')}</Text>
      ) : (
        <Stack gap="lg">
          {metadata ? (
            <Grid
              columns={{
                zero: 'repeat(2, minmax(0, 1fr))',
                sm: 'repeat(3, minmax(0, 1fr))',
                lg: 'repeat(4, minmax(0, 1fr))',
              }}
              gap="xl"
            >
              {metadata.transactionName ? (
                <MetadataItem label={t('Transaction')}>
                  {metadata.transactionName}
                </MetadataItem>
              ) : null}
              {chart ? (
                <MetadataItem label={t('Duration')}>
                  {chart.flamegraph.formatter(chart.duration)}
                </MetadataItem>
              ) : null}
              {chart ? (
                <MetadataItem label={t('Threads')}>{chart.threadCount}</MetadataItem>
              ) : null}
              {metadata.environment ? (
                <MetadataItem label={t('Environment')}>
                  {metadata.environment}
                </MetadataItem>
              ) : null}
              {metadata.release ? (
                <MetadataItem label={t('Release')}>
                  <Version version={metadata.release} anchor={false} />
                </MetadataItem>
              ) : null}
              {metadata.os ? (
                <MetadataItem label={t('OS')}>{metadata.os}</MetadataItem>
              ) : null}
              {metadata.device ? (
                <MetadataItem label={t('Device')}>{metadata.device}</MetadataItem>
              ) : null}
              {metadata.receivedAt ? (
                <MetadataItem label={t('Received')}>
                  <DateTime date={metadata.receivedAt} />
                </MetadataItem>
              ) : null}
            </Grid>
          ) : null}

          {flamegraph ? (
            <Stack gap="sm">
              <Flex justify="end">
                <SegmentedControl
                  aria-label={t('Profile view')}
                  size="xs"
                  value={viewMode}
                  onChange={setViewMode}
                >
                  <SegmentedControl.Item key="aggregated">
                    {t('Left-heavy')}
                  </SegmentedControl.Item>
                  <SegmentedControl.Item key="timeline">
                    {t('Time-ordered')}
                  </SegmentedControl.Item>
                </SegmentedControl>
              </Flex>
              <ErrorBoundary mini>
                <FlamegraphThemeProvider>
                  <Container
                    data-test-id="seer-profile-flamechart"
                    height={PREVIEW_HEIGHT}
                    position="relative"
                  >
                    <FlamegraphPreview
                      anchorAtRoot
                      flamegraph={flamegraph}
                      relativeStartTimestamp={0}
                      relativeStopTimestamp={formatTo(
                        flamegraph.configSpace.width,
                        flamegraph.unit,
                        'second'
                      )}
                      updateFlamegraphView={setCanvasView}
                    />
                  </Container>
                </FlamegraphThemeProvider>
              </ErrorBoundary>
            </Stack>
          ) : null}
        </Stack>
      )}
    </SeerEmbedBlock>
  );
}
