import {useEffect, useState} from 'react';
import {useQueryClient} from '@tanstack/react-query';
import {
  parseAsBoolean,
  parseAsNativeArrayOf,
  parseAsNumberLiteral,
  parseAsString,
  parseAsStringLiteral,
  useQueryState,
  useQueryStates,
} from 'nuqs';

import {CompactSelect} from '@sentry/scraps/compactSelect';
import {InfoText} from '@sentry/scraps/info';
import {Flex, Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';
import {Switch} from '@sentry/scraps/switch';

import * as Layout from 'sentry/components/layouts/thirds';
import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {makeEventsTimeSeriesFilter} from 'sentry/utils/timeSeries/useFetchEventsTimeSeries';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {TopBar} from 'sentry/views/navigation/topBar';

import {AgentHealthPackSetup} from './agentHealthPack';
import {
  LIVE_WINDOWS,
  SESSION_SORTS,
  useHealthMarkers,
  useSessionClassifiers,
  useSessionRegressions,
  useSessionsList,
} from './api';
import {FromIssueBanner} from './fromIssue';
import {HealthMarkerFilter, HealthMarkers, MARKER_SOURCES} from './healthMarkers';
import {LiveIndicator, LiveSessionsPanel} from './liveSessions';
import {
  regressionAnnotations,
  regressionAt,
  SessionRegressionsSummary,
} from './regressions';
import {SessionsAggregatesTable} from './sessionsAggregatesTable';
import {SessionsChart, VISUALIZE_OPTIONS, type VisualizeOption} from './sessionsChart';
import {SessionsSearchBar} from './sessionsSearchBar';
import {SessionsTable} from './sessionsTable';
import {getIssuePathname} from './urls';

/**
 * Attributes worth grouping sessions by; any other attribute can be typed in
 * the URL (`groupBy=flags.new_checkout`).
 */
export const GROUP_BY_OPTIONS = [
  'release',
  'environment',
  'os.name',
  'browser.name',
  'device.family',
  'user.geo.country_code',
  'session.lifecycle',
  'mcp.client.name',
  'sdk.name',
  // The customer account a session belongs to (Explore → Accounts).
  'account.id',
  // The model of a session's conversations, from its classifier verdicts.
  'gen_ai.request.model',
];

const TABLE_TABS = ['aggregates', 'sessions'] as const;
type TableTab = (typeof TABLE_TABS)[number];

const VISUALIZE_VALUES = VISUALIZE_OPTIONS.map(option => option.value);

/**
 * Ranges ending now refresh while live is on: the chart, the table and the
 * marker readouts together, at this pace (the live panel itself refreshes every
 * `LIVE_REFRESH_MS`).
 */
const PAGE_REFRESH_MS = 30_000;

/**
 * The page's live state. Live is on by default for a range that ends now and
 * off for an absolute range, which never changes. `live=0` turns it off.
 */
function useLiveMode() {
  const {selection} = usePageFilters();
  const [live, setLive] = useQueryState('live', parseAsBoolean);
  const endsNow = !selection.datetime.end;
  return {
    endsNow,
    isLive: endsNow && live !== false,
    setLive: (value: boolean) => setLive(value ? null : false),
  };
}

/**
 * The page had History, Live and SLOs modes (`?mode=`). They are one view now:
 * `mode=history` turns live off, `mode=live` and `mode=slos` land on the one
 * view (the SLOs are under Monitors), and the param is dropped from the URL.
 */
function useLegacyModeRedirect() {
  const [{mode}, setLegacy] = useQueryStates(
    {mode: parseAsString, live: parseAsBoolean},
    {history: 'replace'}
  );
  useEffect(() => {
    if (mode === null) {
      return;
    }
    setLegacy({mode: null, ...(mode === 'history' ? {live: false} : {})});
  }, [mode, setLegacy]);
}

/**
 * Refreshes the page's own reads (the chart, the list and the marker readouts) every
 * `PAGE_REFRESH_MS` while live and not paused. Reads keep their previous data
 * while they refetch, so nothing jumps.
 */
function usePageRefresh(enabled: boolean) {
  const queryClient = useQueryClient();
  const organization = useOrganization();
  useEffect(() => {
    if (!enabled) {
      return;
    }
    const path = {organizationIdOrSlug: organization.slug};
    const id = setInterval(() => {
      for (const filter of [
        makeEventsTimeSeriesFilter(organization.slug),
        apiOptions.queryFilter('/organizations/$organizationIdOrSlug/events/', {path}),
        apiOptions.queryFilter('/organizations/$organizationIdOrSlug/sessions-v2/', {
          path,
        }),
      ]) {
        queryClient.invalidateQueries({...filter, refetchType: 'active'});
      }
    }, PAGE_REFRESH_MS);
    return () => clearInterval(id);
  }, [enabled, organization.slug, queryClient]);
}

/**
 * Explore › Sessions › Health, one column: the page filters and search, the
 * open regressions as one row linking to Issues, the default health markers'
 * rates, the chart with the regressions marked on it, and the sessions or
 * aggregates table. Custom markers and classifiers are behind the marker
 * filter. When the range ends now the page is live: the active-now panel
 * leads, and everything refreshes in place.
 */
export default function SessionsContent() {
  const navigate = useNavigate();
  const organization = useOrganization();
  const [
    {
      query,
      groupBy,
      visualize,
      marker: markerId,
      markers: markerSources,
      sort,
      cursor,
      window: liveWindow,
    },
    setParams,
  ] = useQueryStates({
    query: parseAsString.withDefault(''),
    markers: parseAsNativeArrayOf(parseAsStringLiteral(MARKER_SOURCES)).withDefault([]),
    groupBy: parseAsNativeArrayOf(parseAsString).withDefault([]),
    visualize: parseAsStringLiteral(VISUALIZE_VALUES).withDefault('healthy_rate()'),
    marker: parseAsString,
    sort: parseAsStringLiteral(SESSION_SORTS).withDefault('-started'),
    cursor: parseAsString,
    window: parseAsNumberLiteral(LIVE_WINDOWS).withDefault(5),
  });
  const [tab, setTab] = useQueryState(
    'table',
    parseAsStringLiteral(TABLE_TABS).withDefault('sessions')
  );
  useLegacyModeRedirect();
  const {endsNow, isLive, setLive} = useLiveMode();
  const [paused, setPaused] = useState(false);
  usePageRefresh(isLive && !paused);

  const {markers} = useHealthMarkers();
  const selectedMarker = markers.find(marker => marker.id === markerId) ?? null;

  const sessions = useSessionsList({
    query,
    sort,
    cursor: cursor ?? undefined,
    enabled: tab === 'sessions',
  });
  const {data: regressions} = useSessionRegressions({status: 'all'});

  // Each classifier's verdict is a session attribute (`classifier.<attribute>`).
  const {classifiers} = useSessionClassifiers();
  const classifierGroupBys = classifiers.map(
    classifier => `classifier.${classifier.attribute}`
  );
  const groupByOptions = Array.from(
    new Set([...GROUP_BY_OPTIONS, ...classifierGroupBys, ...groupBy]),
    key => ({value: key, label: key})
  );

  return (
    <Layout.Body>
      <TopBar.Slot name="actions">
        <AgentHealthPackSetup />
      </TopBar.Slot>
      <Layout.Main width="full">
        <Stack gap="lg">
          <Flex gap="md" wrap="wrap" align="center">
            <PageFilterBar condensed>
              <ProjectPageFilter />
              <EnvironmentPageFilter />
              <DatePageFilter />
            </PageFilterBar>
            <Flex flex={1} minWidth="300px">
              <SessionsSearchBar
                initialQuery={query}
                searchSource="sessions"
                onSearch={newQuery => setParams({query: newQuery || null, cursor: null})}
              />
            </Flex>
            <Flex gap="sm" align="center">
              <Switch
                checked={isLive}
                disabled={!endsNow}
                onChange={() => setLive(!isLive)}
                aria-label={t('Live')}
              />
              {isLive ? (
                <LiveIndicator paused={paused} />
              ) : (
                <InfoText
                  title={
                    endsNow
                      ? t('Show what is active now, and refresh the page in place')
                      : t('Live needs a range that ends now')
                  }
                >
                  {t('Live')}
                </InfoText>
              )}
            </Flex>
          </Flex>

          <Flex gap="md" wrap="wrap" align="center">
            <HealthMarkerFilter
              sources={markerSources}
              onChange={sources => setParams({markers: sources})}
            />
            <CompactSelect
              menuTitle={t('Visualize')}
              options={VISUALIZE_OPTIONS.map(option => ({...option}))}
              value={visualize}
              onChange={option => setParams({visualize: option.value as VisualizeOption})}
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} prefix={t('Visualize')} />
              )}
            />
            <CompactSelect
              menuTitle={t('Group by')}
              search
              multiple
              clearable
              options={groupByOptions}
              value={groupBy}
              onChange={options =>
                setParams({groupBy: options.map(option => option.value)})
              }
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps} prefix={t('Group by')}>
                  {groupBy.length === 0 ? t('None') : triggerProps.children}
                </OverlayTrigger.Button>
              )}
            />
          </Flex>

          <FromIssueBanner />

          <SessionRegressionsSummary
            refetchInterval={isLive && !paused ? PAGE_REFRESH_MS : false}
          />

          {isLive && (
            <LiveSessionsPanel
              query={query}
              liveWindow={liveWindow}
              onWindowChange={value => setParams({window: value})}
              paused={paused}
              onPausedChange={setPaused}
            />
          )}

          <HealthMarkers
            query={query}
            sources={markerSources}
            selectedMarkerId={markerId}
            onSelectMarker={selected =>
              setParams({marker: selected.id === markerId ? null : selected.id})
            }
          />

          <SessionsChart
            query={query}
            visualize={visualize}
            groupBy={groupBy}
            marker={selectedMarker}
            annotations={regressionAnnotations(regressions ?? [])}
            onAnnotationClick={range => {
              const regression = regressionAt(regressions ?? [], range.start, range.end);
              if (regression) {
                navigate(getIssuePathname(organization.slug, Number(regression.id)));
              }
            }}
          />

          <Flex>
            <SegmentedControl<TableTab>
              aria-label={t('Table')}
              value={tab}
              onChange={setTab}
              size="sm"
            >
              <SegmentedControl.Item key="sessions">
                {t('Sessions')}
              </SegmentedControl.Item>
              <SegmentedControl.Item key="aggregates">
                {t('Aggregates')}
              </SegmentedControl.Item>
            </SegmentedControl>
          </Flex>
          {tab === 'aggregates' ? (
            <SessionsAggregatesTable query={query} groupBy={groupBy} />
          ) : (
            <SessionsTable
              sessions={sessions.data?.json ?? []}
              isPending={sessions.isPending}
              error={sessions.error}
              pageLinks={sessions.data?.headers.Link}
              onCursor={newCursor => setParams({cursor: newCursor ?? null})}
            />
          )}
        </Stack>
      </Layout.Main>
    </Layout.Body>
  );
}
