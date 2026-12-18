import {useEffect, useMemo, useRef, useState} from 'react';
import {useLocation, useNavigationType} from 'react-router';
import {css} from '@emotion/react';
import {IconClock} from '@sentry/icons/clock';
import {IconTimer} from '@sentry/icons/timer';
import {createParser, useQueryState} from 'nuqs';

import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {Flex, Grid} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {DatePageFilter} from 'sentry/components/pageFilters/date/datePageFilter';
import {EnvironmentPageFilter} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {ProjectPageFilter} from 'sentry/components/pageFilters/project/projectPageFilter';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {getQuerySpeedLabel, QuerySpeedMenu} from 'sentry/components/querySpeedMenu';
import {
  DEFAULT_RELEASES_SORT,
  RELEASES_SORT_OPTIONS,
  ReleasesSortOption,
} from 'sentry/constants/releases';
import {t} from 'sentry/locale';
import type {User} from 'sentry/types/user';
import {trackAnalytics} from 'sentry/utils/analytics';
import {defined} from 'sentry/utils/defined';
import * as qs from 'sentry/utils/url/qs';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useUser} from 'sentry/utils/useUser';
import {useUserTeams} from 'sentry/utils/useUserTeams';
import {NavigationTypeSwitcher} from 'sentry/views/insights/browser/webVitals/navigationType/navigationTypeSwitcher';
import {
  hidesNavigationTypeChip,
  showsNavigationTypeSwitcher,
  useNavigationTypeExperiment,
} from 'sentry/views/insights/browser/webVitals/navigationType/utils';

import {AddFilter} from './globalFilter/addFilter';
import {GenericFilterSelector} from './globalFilter/genericFilterSelector';
import {
  getTagKeysInMultipleDatasets,
  globalFilterKeysAreEqual,
  mergeGlobalFilters,
} from './globalFilter/utils';
import {useDashboardChartInterval} from './hooks/useDashboardChartInterval';
import {useDashboardMaxPickableDays} from './hooks/useDashboardMaxPickableDays';
import {
  enqueueDashboardWrite,
  isSavedDashboardId,
  useDashboardQueryPriority,
  useSaveDashboardQueryPriority,
} from './hooks/useDashboardQueryPriority';
import {useDatasetSearchBarData} from './hooks/useDatasetSearchBarData';
import {useInvalidateStarredDashboards} from './hooks/useInvalidateStarredDashboards';
import {checkUserHasEditAccess} from './utils/checkUserHasEditAccess';
import {getPrebuiltDashboardConfig} from './utils/prebuiltConfigs';
import type {PrebuiltDashboardId} from './utils/prebuiltDashboardId';
import {DataSet} from './widgetBuilder/utils';
import {SortableReleasesSelect} from './sortableReleasesSelect';
import type {
  DashboardDetails,
  DashboardFilters,
  DashboardPermissions,
  DashboardQueryPriority,
  GlobalFilter,
} from './types';
import {DashboardFilterKeys} from './types';
import {getDashboardFiltersFromURL} from './utils';

const EMPTY_RELEASES: string[] = [];

export type FiltersBarProps = {
  filters: DashboardFilters;
  hasUnsavedChanges: boolean;
  isEditingDashboard: boolean;
  isPreview: boolean;
  onDashboardFilterChange: (
    activeFilters: DashboardFilters,
    options?: {replace: boolean}
  ) => void;
  dashboard?: DashboardDetails;
  dashboardCreator?: User;
  dashboardPermissions?: DashboardPermissions;
  onAddWidget?: (dataset: DataSet, openWidgetTemplates?: boolean) => void;
  onCancel?: () => void;
  onDashboardQueryPrioritySaved?: (dashboard: DashboardDetails) => void;
  onSave?: () => Promise<void>;
  prebuiltDashboardId?: PrebuiltDashboardId;
  shouldBusySaveButton?: boolean;
  storageNamespace?: string;
  widgetLimitReached?: boolean;
};

export function FiltersBar({
  filters,
  dashboard,
  dashboardPermissions,
  dashboardCreator,
  hasUnsavedChanges,
  isEditingDashboard,
  isPreview,
  onCancel,
  onDashboardFilterChange,
  onDashboardQueryPrioritySaved,
  onSave,
  shouldBusySaveButton,
  prebuiltDashboardId,
  storageNamespace,
}: FiltersBarProps) {
  const {key, search} = useLocation();
  const navigationType = useNavigationType();
  const organization = useOrganization();
  const currentUser = useUser();
  const {teams: userTeams} = useUserTeams();
  const {getSearchBarData, onFilterKeySearch} = useDatasetSearchBarData();
  const isPrebuiltDashboard = defined(prebuiltDashboardId);
  const prebuiltDashboardFilters = prebuiltDashboardId
    ? (getPrebuiltDashboardConfig(prebuiltDashboardId, organization).filters
        .globalFilter ?? [])
    : [];

  const maxPickableDaysOptions = useDashboardMaxPickableDays(dashboard?.widgets);

  // Release sort state - validates and defaults to DATE via custom parser
  const [releaseSort, setReleaseSort] = useQueryState('sortReleasesBy', parseReleaseSort);

  // Reset sort to default if ADOPTION is selected but environment requirement isn't met
  const {selection} = usePageFilters();
  const {environments} = selection;
  useEffect(() => {
    if (releaseSort === ReleasesSortOption.ADOPTION && environments.length !== 1) {
      setReleaseSort(DEFAULT_RELEASES_SORT);
    }
  }, [releaseSort, environments.length, setReleaseSort]);

  const hasEditAccess = checkUserHasEditAccess(
    currentUser,
    userTeams,
    organization,
    dashboardPermissions,
    dashboardCreator
  );

  const invalidateStarredDashboards = useInvalidateStarredDashboards();
  const dashboardFiltersFromURL = useMemo(
    () => getDashboardFiltersFromURL(qs.parse(search)),
    [search]
  );

  const selectedReleases =
    dashboardFiltersFromURL?.[DashboardFilterKeys.RELEASE] ??
    filters?.[DashboardFilterKeys.RELEASE] ??
    EMPTY_RELEASES;

  const savedFilters = filters?.[DashboardFilterKeys.GLOBAL_FILTER];
  const defaultFilters = savedFilters?.length ? savedFilters : prebuiltDashboardFilters;
  const urlFilters = dashboardFiltersFromURL?.[DashboardFilterKeys.GLOBAL_FILTER];
  const [activeGlobalFilters, setActiveGlobalFilters] = useState<GlobalFilter[]>(() => {
    if (!urlFilters?.length) {
      return urlFilters ?? defaultFilters;
    }

    const nonOverlapping = defaultFilters.filter(
      saved => !urlFilters.some(url => globalFilterKeysAreEqual(saved, url))
    );
    return [...nonOverlapping, ...urlFilters];
  });

  const [previousLocationKey, setPreviousLocationKey] = useState(key);
  if (previousLocationKey !== key) {
    setPreviousLocationKey(key);
    if (navigationType === 'POP') {
      // History entries are complete selections. A missing key restores the
      // dashboard defaults, while an explicitly empty key clears them.
      setActiveGlobalFilters(urlFilters ?? defaultFilters);
    } else if (urlFilters) {
      // Other components can push a partial set of overrides.
      setActiveGlobalFilters(
        urlFilters.length ? mergeGlobalFilters(activeGlobalFilters, urlFilters) : []
      );
    }
  }

  // A shared link or another component can supply only part of the selection.
  // Complete that entry in place so widgets and Forward see the same filters.
  const syncedLocationKey = useRef<string | null>(null);
  useEffect(() => {
    if (syncedLocationKey.current === key) {
      return;
    }
    syncedLocationKey.current = key;

    if (
      urlFilters &&
      urlFilters.length > 0 &&
      activeGlobalFilters.length > urlFilters.length
    ) {
      onDashboardFilterChange(
        {
          [DashboardFilterKeys.RELEASE]: selectedReleases,
          [DashboardFilterKeys.GLOBAL_FILTER]: activeGlobalFilters,
        },
        {replace: true}
      );
    }
  }, [activeGlobalFilters, key, onDashboardFilterChange, selectedReleases, urlFilters]);

  const updateGlobalFilters = (newGlobalFilters: GlobalFilter[]) => {
    setActiveGlobalFilters(newGlobalFilters);
    onDashboardFilterChange({
      [DashboardFilterKeys.RELEASE]: selectedReleases,
      [DashboardFilterKeys.GLOBAL_FILTER]: newGlobalFilters,
    });
  };

  const hasTemporaryFilters = activeGlobalFilters.some(filter => filter.isTemporary);

  // The insights route omits `prebuiltDashboardId`, since passing it would
  // surface the prebuilt chips there, so fall back to the dashboard's own ID.
  const {isEnabled: isNavigationTypeExperimentEnabled} = useNavigationTypeExperiment(
    prebuiltDashboardId ?? dashboard?.prebuiltId
  );
  const isNavigationTypeSwitcherShown = showsNavigationTypeSwitcher(
    activeGlobalFilters,
    organization,
    isNavigationTypeExperimentEnabled
  );
  const visibleGlobalFilters = activeGlobalFilters.filter(
    filter =>
      !hidesNavigationTypeChip(filter, organization, isNavigationTypeSwitcherShown)
  );
  const tagKeysInMultipleDatasets = getTagKeysInMultipleDatasets(visibleGlobalFilters);

  const [chartInterval, setChartInterval, intervalOptions] = useDashboardChartInterval();
  const {
    enabled: showQueryPriority,
    priority,
    setPriority,
  } = useDashboardQueryPriority(dashboard?.queryPriority);
  const {mutateAsync: saveQueryPriority} = useSaveDashboardQueryPriority();
  // Bumps when the selection is replaced, so an older request does not start
  // or update the page. Unmount is separate: the write still goes out, but
  // its result must not land on whatever page is open now.
  const queryPrioritySaveId = useRef(0);
  const queryPriorityUnmounted = useRef(false);
  useEffect(
    () => () => {
      queryPriorityUnmounted.current = true;
    },
    []
  );
  const handleQueryPriorityChange = (value: DashboardQueryPriority) => {
    const previous = priority;
    setPriority(value);
    // Viewers can still change the selection for this visit. Only an editor
    // of a saved dashboard writes it back.
    if (!hasEditAccess || isPreview || !dashboard || !isSavedDashboardId(dashboard.id)) {
      return;
    }
    // Compare the selection the user already sees. Props can still hold the
    // previous saved value after a save finishes, and using them would skip
    // the write that puts the old value back.
    if (previous === value) {
      return;
    }
    const saveId = ++queryPrioritySaveId.current;
    const dashboardId = dashboard.id;
    enqueueDashboardWrite(async () => {
      if (saveId !== queryPrioritySaveId.current) {
        return;
      }
      try {
        const updated = await saveQueryPriority({dashboardId, queryPriority: value});
        if (
          updated &&
          saveId === queryPrioritySaveId.current &&
          !queryPriorityUnmounted.current
        ) {
          onDashboardQueryPrioritySaved?.(updated);
        }
      } catch {
        // The mutation already reports the error. Put the dropdown back only
        // when the failed selection is still the one on screen.
        if (saveId === queryPrioritySaveId.current && !queryPriorityUnmounted.current) {
          setPriority(previous);
        }
      }
    });
  };
  const queryPriorityLabel = getQuerySpeedLabel(priority);
  return (
    <Flex
      align={{zero: 'stretch', xl: 'start'}}
      direction={{zero: 'column', xl: 'row'}}
      wrap="wrap"
      gap="lg"
      marginBottom="0"
      padding="lg xl xl"
    >
      <Flex
        css={css`
          & button[aria-haspopup] {
            height: 100%;
            width: 100%;
          }
        `}
        direction="row"
        flex={{zero: '0 1 auto', xl: `1 1 ${FILTERS_ROW_FLEX_BASIS_PX}px`}}
        gap="lg"
        minWidth={0}
        wrap="wrap"
      >
        <PageFilterBar condensed>
          <ProjectPageFilter
            disabled={isEditingDashboard}
            storageNamespace={storageNamespace}
            onChange={() => {
              trackAnalytics('dashboards2.filter.change', {
                organization,
                filter_type: 'project',
              });
            }}
          />
          <EnvironmentPageFilter
            disabled={isEditingDashboard}
            storageNamespace={storageNamespace}
            onChange={() => {
              trackAnalytics('dashboards2.filter.change', {
                organization,
                filter_type: 'environment',
              });
            }}
          />
          <DatePageFilter
            disabled={isEditingDashboard}
            maxPickableDays={maxPickableDaysOptions.maxPickableDays}
            onChange={() => {
              trackAnalytics('dashboards2.filter.change', {
                organization,
                filter_type: 'date',
              });
            }}
          />
        </PageFilterBar>
        <SortableReleasesSelect
          sortBy={releaseSort}
          selectedReleases={selectedReleases}
          isDisabled={isEditingDashboard}
          handleChangeFilter={activeFilters => {
            onDashboardFilterChange({
              ...activeFilters,
              [DashboardFilterKeys.GLOBAL_FILTER]: activeGlobalFilters,
            });
          }}
          onSortChange={setReleaseSort}
        />
        {isNavigationTypeSwitcherShown && (
          <NavigationTypeSwitcher
            globalFilters={activeGlobalFilters}
            onChange={updateGlobalFilters}
          />
        )}
        {visibleGlobalFilters.map(filter => (
          <GenericFilterSelector
            disableRemoveFilter={
              isPrebuiltDashboard &&
              prebuiltDashboardFilters.some(
                prebuiltFilter =>
                  prebuiltFilter.tag.key === filter.tag.key &&
                  prebuiltFilter.dataset === filter.dataset
              )
            }
            key={`${filter.tag.key}:${filter.dataset}:${filter.value}`}
            globalFilter={filter}
            showDatasetLabel={tagKeysInMultipleDatasets.has(filter.tag.key)}
            searchBarData={getSearchBarData(filter.dataset)}
            onUpdateFilter={updatedFilter => {
              updateGlobalFilters(
                activeGlobalFilters.map(f =>
                  globalFilterKeysAreEqual(f, updatedFilter) ? updatedFilter : f
                )
              );
            }}
            onRemoveFilter={removedFilter => {
              updateGlobalFilters(
                activeGlobalFilters.filter(
                  f => !globalFilterKeysAreEqual(f, removedFilter)
                )
              );
              trackAnalytics('dashboards2.global_filter.remove', {organization});
            }}
          />
        ))}
        <AddFilter
          globalFilters={activeGlobalFilters}
          getSearchBarData={getSearchBarData}
          onFilterKeySearch={onFilterKeySearch}
          onAddFilter={newFilter => {
            updateGlobalFilters([...activeGlobalFilters, newFilter]);
            trackAnalytics('dashboards2.global_filter.add', {organization});
          }}
        />
        {!hasTemporaryFilters &&
          hasUnsavedChanges &&
          !isEditingDashboard &&
          !isPreview && (
            <Grid flow="column" align="center" gap="md">
              <Button
                tooltipProps={{
                  title:
                    !hasEditAccess &&
                    t('You do not have permission to edit this dashboard'),
                }}
                variant="primary"
                onClick={async () => {
                  await onSave?.();
                  invalidateStarredDashboards();
                }}
                disabled={!hasEditAccess}
                busy={shouldBusySaveButton}
              >
                {isPrebuiltDashboard ? t('Save for Everyone') : t('Save')}
              </Button>
              <Button
                data-test-id="filter-bar-cancel"
                onClick={() => {
                  onCancel?.();
                  setActiveGlobalFilters(defaultFilters);
                  // Push saved filters (not display fallback) to avoid a
                  // URL/DB mismatch that re-triggers hasUnsavedFilterChanges
                  onDashboardFilterChange(filters);
                }}
              >
                {t('Cancel')}
              </Button>
            </Grid>
          )}
      </Flex>
      <Grid flow="column" align="center" gap="md">
        {showQueryPriority && (
          <QuerySpeedMenu
            menuWidth={240}
            onChange={handleQueryPriorityChange}
            trigger={triggerProps => (
              <OverlayTrigger.Button
                {...triggerProps}
                icon={<IconTimer />}
                aria-label={t('Query Speed: %s', queryPriorityLabel)}
              >
                {queryPriorityLabel}
              </OverlayTrigger.Button>
            )}
            value={priority}
          />
        )}
        <CompactSelect
          value={chartInterval}
          onChange={option => setChartInterval(option.value)}
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} icon={<IconClock />} />
          )}
          menuTitle={t('Interval')}
          options={intervalOptions}
        />
      </Grid>
    </Flex>
  );
}

const parseReleaseSort = createParser({
  parse: (value: string): ReleasesSortOption => {
    if (value in RELEASES_SORT_OPTIONS) {
      return value as ReleasesSortOption;
    }
    return DEFAULT_RELEASES_SORT;
  },
  serialize: (value: ReleasesSortOption): string => value,
}).withDefault(DEFAULT_RELEASES_SORT);

// Filters row starts wrapping siblings at this width.
const FILTERS_ROW_FLEX_BASIS_PX = 480;
