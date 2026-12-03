import {useCallback, useEffect, useMemo, useState} from 'react';
import {Navigate, Outlet} from 'react-router';
import * as Sentry from '@sentry/react';
import {useQueryClient} from '@tanstack/react-query';
import isEqual from 'lodash/isEqual';
import {
  createLoader,
  parseAsBoolean,
  parseAsString,
  parseAsStringLiteral,
  useQueryState,
  useQueryStates,
} from 'nuqs';

import {useDrawer} from '@sentry/scraps/drawer';
import {Container} from '@sentry/scraps/layout';

import {FloatingFeedbackButton} from 'sentry/components/feedbackButton/floatingFeedbackButton';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {PageFiltersContainer} from 'sentry/components/pageFilters/container';
import {MissingProjectMembership} from 'sentry/components/projects/missingProjectMembership';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {TourContextProvider} from 'sentry/components/tours/components';
import {useAssistant} from 'sentry/components/tours/useAssistant';
import {featureFlagDrawerPlatforms} from 'sentry/data/platformCategories';
import {t} from 'sentry/locale';
import {legacyLocationDescriptorToTo} from 'sentry/router/legacy/location';
import {GroupStore} from 'sentry/stores/groupStore';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {GroupStatus} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {stripAnsi} from 'sentry/utils/ansiEscapeCodes';
import {getUtcDateString} from 'sentry/utils/dates';
import {defined} from 'sentry/utils/defined';
import {
  getAnalyticsDataForEvent,
  getAnalyticsDataForGroup,
  getMessage,
  getTitle,
} from 'sentry/utils/events';
import {getConfigForIssueType} from 'sentry/utils/issueTypeConfig';
import {useDetailedProject} from 'sentry/utils/project/useDetailedProject';
import {getAnalyicsDataForProject} from 'sentry/utils/projects';
import {RequestError} from 'sentry/utils/requestError/requestError';
import {useDisableRouteAnalytics} from 'sentry/utils/routeAnalytics/useDisableRouteAnalytics';
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {normalizeUrl} from 'sentry/utils/url/normalizeUrl';
import {useApi} from 'sentry/utils/useApi';
import {useLocation} from 'sentry/utils/useLocation';
import {useMemoWithPrevious} from 'sentry/utils/useMemoWithPrevious';
import {useNavigate} from 'sentry/utils/useNavigate';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {useUser} from 'sentry/utils/useUser';
import {loadQueryParamsFromLocation} from 'sentry/views/explore/queryParams/parsers';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';

import {hasAutofixPage, makeSeerLocation} from './autofix/utils';
import {useDistributionsDrawerTagKey} from './groupDistributions/distributionsDrawerQuery';
import {useGroupDistributionsDrawer} from './groupDistributions/useGroupDistributionsDrawer';
import GroupEventDetails from './groupEventDetails/groupEventDetails';
import {useAiConfig} from './hooks/useAiConfig';
import {useIssueActivityDrawer} from './hooks/useIssueActivityDrawer';
import {useMergedIssuesDrawer} from './hooks/useMergedIssuesDrawer';
import {useSimilarIssuesDrawer} from './hooks/useSimilarIssuesDrawer';
import {useOpenSeerDrawer} from './sidebar/seerDrawer';
import {ERROR_TYPES} from './constants';
import {GroupDataContextProvider} from './groupDataContext';
import {GroupDetailsLayout} from './groupDetailsLayout';
import {GroupIdProvider, useGroupId} from './groupIdContext';
import {
  ISSUE_DETAILS_TOUR_GUIDE_KEY,
  IssueDetailsTourModal,
  IssueDetailsTourContext,
  ORDERED_ISSUE_DETAILS_TOUR,
  type IssueDetailsTour,
} from './issueDetailsTour';
import {issueDrawerQueryParsers, makeIssueDrawerLocation} from './issueDrawer';
import {IssueDrawer, Tab} from './types';
import {useEngagedViewTracking} from './useEngagedViewTracking';
import {groupApiOptions, shouldExpandDerivedData, useGroup} from './useGroup';
import {useGroupDetailsRoute} from './useGroupDetailsRoute';
import {RESERVED_EVENT_IDS, useGroupEvent} from './useGroupEvent';
import {
  getGroupReprocessingStatus,
  markEventSeen,
  ReprocessingStatus,
  useDefaultIssueEvent,
  useEnvironmentsFromUrl,
} from './utils';

type Error = (typeof ERROR_TYPES)[keyof typeof ERROR_TYPES] | null;

// Issue list links add `_allp` ("all projects") when no project is selected, so this page doesn't pin the issue's project into the URL and Back returns to the unfiltered list (#14731).
const allProjectsQueryParsers = {_allp: parseAsString, project: parseAsString};

const loadAllProjectsQuery = createLoader(allProjectsQueryParsers);

const seerRedirectQueryParsers = {
  seerDrawer: parseAsStringLiteral(['true']),
  seerDrawerAction: parseAsString,
};

const trackViewQueryParsers = {
  alert_date: parseAsString,
  alert_rule_id: parseAsString,
  alert_type: parseAsString,
  notification_uuid: parseAsString,
  query: parseAsString,
  ref_fallback: parseAsString,
};

type FetchGroupDetailsState = {
  error: boolean;
  errorType: Error;
  event: Event | null;
  group: Group | null;
  loadingEvent: boolean;
  loadingGroup: boolean;
  refetchData: () => void;
  refetchGroup: () => void;
};

interface GroupDetailsContentProps {
  children: React.ReactNode;
  event: Event | null;
  group: Group;
  isContextLoading: boolean;
  project: Project;
}

function getFetchDataRequestErrorType(status?: number | null): Error {
  if (!status) {
    return null;
  }

  if (status === 404) {
    return ERROR_TYPES.GROUP_NOT_FOUND;
  }

  if (status === 403) {
    return ERROR_TYPES.MISSING_MEMBERSHIP;
  }

  return null;
}

function getReprocessingNewRoute({
  orgSlug,
  group,
  currentTab,
  baseUrl,
  location,
  currentGroupId,
}: {
  /**
   * The requested group ID to compare against the group ID that was loaded.
   */
  currentGroupId: string;
  group: Group;
  location: ReturnType<typeof useLocation>;
  orgSlug: string;
} & ReturnType<typeof useGroupDetailsRoute>) {
  const {id: nextGroupId} = group;

  const reprocessingStatus = getGroupReprocessingStatus(group);
  const isActivityDrawerOpen = location.query.drawer === IssueDrawer.ACTIVITY;

  if (currentGroupId !== nextGroupId) {
    // Redirects to the activity drawer
    if (
      reprocessingStatus === ReprocessingStatus.REPROCESSED_AND_HASNT_EVENT &&
      !isActivityDrawerOpen
    ) {
      return makeIssueDrawerLocation({
        drawer: IssueDrawer.ACTIVITY,
        location: {pathname: baseUrl, query: location.query},
        query: {groupId: nextGroupId},
      });
    }

    return normalizeUrl({
      pathname: `/organizations/${orgSlug}/issues/${nextGroupId}/`,
      query: location.query,
    });
  }

  if (
    reprocessingStatus === ReprocessingStatus.REPROCESSING &&
    currentTab !== Tab.DETAILS
  ) {
    return {pathname: baseUrl, query: location.query};
  }

  if (
    reprocessingStatus === ReprocessingStatus.REPROCESSED_AND_HASNT_EVENT &&
    !isActivityDrawerOpen &&
    currentTab !== Tab.USER_FEEDBACK
  ) {
    return makeIssueDrawerLocation({
      drawer: IssueDrawer.ACTIVITY,
      location: {pathname: baseUrl, query: location.query},
    });
  }

  return;
}

function useRefetchGroupForReprocessing({
  refetchGroup,
}: Pick<FetchGroupDetailsState, 'refetchGroup'>) {
  useEffect(() => {
    const refetchInterval = window.setInterval(refetchGroup, 30000);

    return () => {
      window.clearInterval(refetchInterval);
    };
  }, [refetchGroup]);
}

/**
 * This is a temporary measure to ensure that the GroupStore and query cache
 * are both up to date while we are still using both in the issue details page.
 * Once we remove all references to GroupStore in the issue details page we
 * should remove this.
 */
function useSyncGroupStore(groupId: string, incomingEnvs: string[]) {
  const queryClient = useQueryClient();
  const organization = useOrganization();

  // It's possible the overview page is still unloading the store
  useEffect(() => {
    return GroupStore.subscribe(() => {
      const [storeGroup] = GroupStore.getState();
      if (
        defined(storeGroup) &&
        storeGroup.id === groupId &&
        // Check for properties that are only set after the group has been loaded
        defined(storeGroup.participants) &&
        defined(storeGroup.activity)
      ) {
        queryClient.setQueryData(
          groupApiOptions({
            groupId: storeGroup.id,
            organizationSlug: organization.slug,
            environments: incomingEnvs,
            expandDerivedData: shouldExpandDerivedData(organization),
          }).queryKey,
          prev => (prev ? {...prev, json: storeGroup as Group} : prev)
        );
      }
    });
  }, [groupId, incomingEnvs, organization, queryClient]);
}

export function useFetchGroupDetails(): FetchGroupDetailsState {
  const api = useApi();
  const organization = useOrganization();
  const location = useLocation();
  const {eventId} = useParams<{eventId?: string}>();
  const groupId = useGroupId();
  const navigate = useNavigate();
  const {projects} = useProjects();

  const [allProjectChanged, setAllProjectChanged] = useState(false);
  const [, setAllProjectsQuery] = useQueryStates(allProjectsQueryParsers);

  const {currentTab, baseUrl} = useGroupDetailsRoute();
  const environments = useEnvironmentsFromUrl();

  const {
    data: event,
    isPending: loadingEvent,
    refetch: refetchEvent,
  } = useGroupEvent({groupId, eventId});

  const {
    data: groupData,
    isPending: loadingGroup,
    isError: isGroupError,
    error: groupError,
    refetch: refetchGroupCall,
  } = useGroup({groupId});

  /**
   * Allows issue details to keep displaying the previous event while the new event is loading.
   * This lives here because the event components are unmounted
   * between route changes like latest event => eventId
   */
  const previousEvent = useMemoWithPrevious<{event: Event; groupId: string} | null>(
    previousInstance => {
      if (event) {
        return {event, groupId};
      }
      return previousInstance;
    },
    [event, groupId]
  );

  // If the environment changes, we need to refetch the group, but we can
  // still display the previous group while the new group is loading.
  const previousGroupData = useMemoWithPrevious<{
    cachedGroup: typeof groupData | null;
    previousEnvironments: typeof environments | null;
    previousGroupData: typeof groupData | null;
  }>(
    previousInstance => {
      // Preserve the previous group if:
      // - New group is not yet available
      // - Previously we had group data
      // - The previous group id is the same as the current group id
      // - The previous environments are not the same as the current environments
      if (
        !groupData &&
        previousInstance?.cachedGroup?.id === groupId &&
        !isEqual(previousInstance.previousEnvironments, environments)
      ) {
        return {
          previousGroupData: previousInstance.previousGroupData,
          previousEnvironments: previousInstance.previousEnvironments,
          cachedGroup: previousInstance.cachedGroup,
        };
      }

      // If group data is available, store in memo for comparison later
      return {
        cachedGroup: groupData,
        previousEnvironments: environments,
        previousGroupData: null,
      };
    },
    [groupData, environments, groupId]
  );

  const group = groupData ?? previousGroupData.cachedGroup ?? null;

  useEffect(() => {
    if (defined(group)) {
      GroupStore.loadInitialData([group]);
    }
    // oxlint-disable-next-line react/exhaustive-effect-dependencies
  }, [groupId, group]);

  useSyncGroupStore(groupId, environments);

  useEffect(() => {
    if (group && event) {
      const reprocessingNewRoute = getReprocessingNewRoute({
        group,
        currentTab,
        location,
        baseUrl,
        currentGroupId: groupId,
        orgSlug: organization.slug,
      });

      if (reprocessingNewRoute) {
        navigate(reprocessingNewRoute, {replace: true});
      }
    }
  }, [group, event, location, currentTab, baseUrl, navigate, organization.slug, groupId]);

  useEffect(() => {
    const matchingProjectSlug = group?.project?.slug;

    if (!matchingProjectSlug) {
      return;
    }

    const project = projects.find(p => p.id === group?.project.id);
    if (!group.hasSeen && project?.isMember) {
      markEventSeen(api, organization.slug, matchingProjectSlug, groupId);
    }
  }, [api, group?.hasSeen, group?.project, organization.slug, groupId, projects]);

  useEffect(() => {
    const {_allp: allProjectsFlag, project: urlProject} = loadAllProjectsQuery(
      window.location.search
    );

    // We use _allp as a temporary measure to know they came from the
    // issue list page with no project selected (all projects included in
    // filter).
    //
    // If it is not defined, we add the locked project id to the URL
    // (this is because if someone navigates directly to an issue on
    // single-project priveleges, then goes back - they were getting
    // assigned to the first project).
    //
    // If it is defined, we do not so that our back button will bring us
    // to the issue list page with no project selected instead of the
    // locked project.
    if (
      urlProject === null &&
      !allProjectsFlag &&
      !allProjectChanged &&
      group?.project.id
    ) {
      setAllProjectsQuery({project: group.project.id});
    }

    if (allProjectsFlag && !allProjectChanged) {
      // We delete _allp from the URL to keep the hack a bit cleaner, but
      // this is not an ideal solution and will ultimately be replaced with
      // something smarter.
      setAllProjectsQuery({_allp: null, project: null});
      // oxlint-disable-next-line react/set-state-in-effect
      setAllProjectChanged(true);
    }
  }, [group?.project.id, allProjectChanged, setAllProjectsQuery]);

  const errorType =
    groupError instanceof RequestError
      ? getFetchDataRequestErrorType(groupError.status)
      : null;
  useEffect(() => {
    if (isGroupError) {
      Sentry.captureException(groupError);
    }
  }, [isGroupError, groupError]);

  const refetchGroup = useCallback(() => {
    if (group?.status !== GroupStatus.REPROCESSING || loadingGroup || loadingEvent) {
      return;
    }

    refetchGroupCall();
  }, [group, loadingGroup, loadingEvent, refetchGroupCall]);

  const refetchData = useCallback(() => {
    refetchEvent();
    refetchGroupCall();
  }, [refetchGroupCall, refetchEvent]);

  // Refetch when group is stale
  useEffect(() => {
    if (group && (group as Group & {stale?: boolean}).stale) {
      refetchGroup();
    }
  }, [refetchGroup, group]);

  useRefetchGroupForReprocessing({refetchGroup});

  useEffect(() => {
    return () => {
      GroupStore.reset();
    };
  }, []);

  return {
    loadingEvent,
    loadingGroup,
    group,
    // Only retain an event while loading another event from the same issue.
    event:
      event ??
      (loadingEvent && previousEvent?.groupId === groupId ? previousEvent.event : null),
    errorType,
    error: isGroupError,
    refetchData,
    refetchGroup,
  };
}

function useLoadedEventType() {
  const params = useParams<{eventId?: string}>();
  const defaultIssueEvent = useDefaultIssueEvent();

  switch (params.eventId) {
    case undefined:
      return defaultIssueEvent;
    case 'latest':
    case 'oldest':
      return params.eventId;
    default:
      return 'event_id';
  }
}

function useTrackView({
  group,
  event,
  project,
  tab,
  drawer,
  organization,
  hasAutofixQuota,
}: {
  drawer: IssueDrawer | null;
  event: Event | null;
  group: Group | null;
  hasAutofixQuota: boolean;
  organization: Organization;
  tab: Tab;
  project?: Project;
}) {
  const location = useLocation();
  const {alert_date, alert_rule_id, alert_type, ref_fallback, query, notification_uuid} =
    loadQueryParamsFromLocation(trackViewQueryParsers, location);
  const groupEventType = useLoadedEventType();
  const user = useUser();

  useRouteAnalyticsEventNames('issue_details.viewed', 'Issue Details: Viewed');
  useRouteAnalyticsParams({
    ...getAnalyticsDataForGroup(group),
    ...getAnalyticsDataForEvent(event),
    ...getAnalyicsDataForProject(project),
    tab,
    drawer: drawer ?? undefined,
    query: query ?? undefined,
    // Alert properties track if the user came from email/slack alerts
    alert_date: alert_date === null ? undefined : getUtcDateString(Number(alert_date)),
    alert_rule_id: alert_rule_id ?? undefined,
    alert_type: alert_type ?? undefined,
    ref_fallback: ref_fallback ?? undefined,
    group_event_type: groupEventType,
    prefers_streamlined_ui: user?.options?.prefersIssueDetailsStreamlinedUI ?? false,
    enforced_streamlined_ui: user?.options?.prefersIssueDetailsStreamlinedUI === null,
    org_streamline_only: organization.streamlineOnly ?? undefined,
    has_seer_access: hasAutofixQuota,
    notification_uuid: notification_uuid ?? undefined,
  });
  // Set default values for properties that may be updated in subcomponents.
  // Must be separate from the above values, otherwise the actual values filled in
  // by subcomponents may be overwritten when the above values change.
  useRouteAnalyticsParams({
    // Will be updated by StacktraceLink if there is a stacktrace link
    stacktrace_link_viewed: false,
    // Only updated by the replay trace view
    trace_status: 'none',
    // Will be updated in ReplayBadge if there are replays
    group_has_replay: false,
    // Will be updated by useLogEventReplayStatus if there is a replay
    event_replay_status: 'none',
    // Will be updated in SuspectCommits if there are suspect commits
    num_suspect_commits: 0,
    suspect_commit_calculation: 'no suspect commit',
    // Not updated by any component
    autofix_status: 'none',
    // Not updated by any component
    has_summary: null,
    // Will be updated in AutofixPreviews if autofix root cause is available
    has_root_cause: null,
    // Will be updated in AutofixPreviews if autofix solution is available
    has_solution: null,
    // Will be updated in AutofixPreviews if autofix code changes are available
    has_coded_solution: null,
    // Will be updated in AutofixPreviews if autofix PR is available
    has_pr: null,
  });
  useDisableRouteAnalytics(!group || !event || !project);
}

function GroupDetailsContentError({
  errorType,
  onRetry,
}: {
  errorType: Error;
  onRetry: () => void;
}) {
  const organization = useOrganization();
  const [projectId] = useQueryState('project', parseAsString);

  const {projects} = useProjects();
  const project = projects.find(proj => proj.id === projectId);

  switch (errorType) {
    case ERROR_TYPES.GROUP_NOT_FOUND:
      return (
        <GroupLoadingError message={t('The issue you were looking for was not found.')} />
      );

    case ERROR_TYPES.MISSING_MEMBERSHIP:
      return (
        <Container padding="lg">
          <MissingProjectMembership organization={organization} project={project} />
        </Container>
      );
    default:
      return <GroupLoadingError onRetry={onRetry} />;
  }
}

type IssueView =
  | 'specific-event'
  | 'events-list'
  | 'issue-overview'
  | 'replays'
  | 'attachments'
  | 'distributions'
  | 'distributions-tag-detail'
  | 'autofix';

const ISSUE_VIEW_PREAMBLES: Record<IssueView, string> = {
  'specific-event':
    'Sentry issue detail page. The user is viewing a specific event — You can get event details with the eventId below to see what they see.',
  'events-list':
    'Sentry issue events list. The user is browsing all events for this issue. You can search live telemetry to query events matching this issue.',
  replays:
    'Sentry issue replays tab. The user is viewing session replays where this issue occurred. You can search replays to find sessions that encountered this error, or get replay details for a specific session.',
  attachments:
    'Sentry issue attachments tab. The user is viewing files attached to events for this issue (screenshots, crash reports, minidumps). You can get event attachments to inspect specific files.',
  distributions:
    'Sentry issue distributions (tags) tab. The user is viewing how this issue is distributed across tag values. You can get issue tag values for breakdown by browser, environment, URL, release, OS, device, or any other tag.',
  'distributions-tag-detail':
    'Sentry issue tag detail page. The user is drilling into a specific tag distribution. You can get issue tag values for the tagKey below to see exact counts and percentages.',
  'issue-overview':
    'Sentry issue detail page. Shows a single grouped issue with its latest event.',
  autofix:
    "Sentry issue autofix tab. The user is viewing Seer's analysis of this issue — root cause, proposed solution, code changes and any pull requests it opened.",
};

function getIssueDetailContextHint(view: IssueView): string {
  const preamble = ISSUE_VIEW_PREAMBLES[view];
  const shortIdNote = 'shortId is the human-readable issue identifier (e.g. PROJ-123). ';
  const tools =
    'You can get issue details for aggregate stats and stack trace, get event details for a specific error event, ' +
    'and search live telemetry for related spans/errors/logs/metrics. ' +
    "If an autofix section appears in the page context below, Sentry's Autofix has already analyzed this issue — use that analysis as a starting point if needed.";
  return `${preamble} ${shortIdNote}${tools}`;
}

function GroupDetailsContentInner({
  children,
  group,
  project,
  event,
  isContextLoading,
}: GroupDetailsContentProps) {
  const organization = useOrganization();
  const includeFlagDistributions = featureFlagDrawerPlatforms.includes(
    project.platform ?? 'other'
  );
  const {currentTab} = useGroupDetailsRoute();
  const location = useLocation();
  const {openDistributionsDrawer} = useGroupDistributionsDrawer({
    group,
    includeFeatureFlagsTab: includeFlagDistributions,
  });
  const {openSimilarIssuesDrawer} = useSimilarIssuesDrawer({group, project});
  const {openMergedIssuesDrawer} = useMergedIssuesDrawer({group, project});
  const {openIssueActivityDrawer} = useIssueActivityDrawer({group});
  const {openSeerDrawer} = useOpenSeerDrawer({group, project});
  const {isAnyDrawerOpen, closeDrawer} = useDrawer();

  const autofixPage = hasAutofixPage(organization);
  // nuqs flips these as soon as the drawer closes, before the URL catches up, so
  // closing the drawer doesn't reopen it.
  const [seerDrawer] = useQueryState('seerDrawer', parseAsBoolean.withDefault(false));
  const [drawer] = useQueryState('drawer', issueDrawerQueryParsers.drawer);
  const tagKey = useDistributionsDrawerTagKey();
  // Autofix has its own tab behind the flag, so legacy `?seerDrawer=true` links
  // are redirected there instead of opening the drawer. This reads the router
  // location, which updates with the redirect, so it renders only once.
  const seerRedirectQuery = loadQueryParamsFromLocation(
    seerRedirectQueryParsers,
    location
  );
  const redirectToAutofixTab = autofixPage && seerRedirectQuery.seerDrawer === 'true';

  const {hasAutofixQuota} = useAiConfig(group, project);

  // Drawers render the issue they were opened with. This component is keyed on
  // the issue, so moving to another issue, such as after merging similar
  // issues, closes them here and the effect below reopens them for the new one.
  useEffect(() => closeDrawer, [closeDrawer]);

  useEffect(() => {
    if (isAnyDrawerOpen) {
      return;
    }

    if (seerDrawer && !autofixPage) {
      openSeerDrawer();
      return;
    }

    if (drawer === IssueDrawer.DISTRIBUTIONS) {
      // Tag and feature flag distributions.
      openDistributionsDrawer();
    } else if (drawer === IssueDrawer.SIMILAR_ISSUES) {
      openSimilarIssuesDrawer();
    } else if (drawer === IssueDrawer.MERGED) {
      openMergedIssuesDrawer();
    } else if (drawer === IssueDrawer.ACTIVITY) {
      openIssueActivityDrawer();
    }
  }, [
    drawer,
    isAnyDrawerOpen,
    autofixPage,
    seerDrawer,
    openDistributionsDrawer,
    openSimilarIssuesDrawer,
    openMergedIssuesDrawer,
    openIssueActivityDrawer,
    openSeerDrawer,
  ]);

  useTrackView({
    group,
    event,
    project,
    tab: currentTab,
    drawer,
    organization,
    hasAutofixQuota,
  });

  useEngagedViewTracking({group, project});

  const {eventId: eventIdParam} = useParams<{eventId?: string}>();

  const distributionsTagKey = drawer === IssueDrawer.DISTRIBUTIONS ? tagKey : undefined;

  let issueView: IssueView = 'issue-overview';
  if (drawer === IssueDrawer.DISTRIBUTIONS) {
    // The drawer covers the page, so it is what the user is looking at.
    issueView = distributionsTagKey ? 'distributions-tag-detail' : 'distributions';
  } else if (eventIdParam && !RESERVED_EVENT_IDS.has(eventIdParam)) {
    issueView = 'specific-event';
  } else if (currentTab === Tab.EVENTS) {
    issueView = 'events-list';
  } else if (currentTab === Tab.REPLAYS) {
    issueView = 'replays';
  } else if (currentTab === Tab.ATTACHMENTS) {
    issueView = 'attachments';
  } else if (currentTab === Tab.AUTOFIX) {
    issueView = 'autofix';
  }

  useLLMContext(
    {
      contextHint: getIssueDetailContextHint(issueView),
      shortId: group.shortId,
      title: group.title,
      level: group.level,
      status: group.status,
      substatus: group.substatus,
      priority: group.priority,
      issueType: group.issueType,
      subtitle: group.metadata?.value,
      culprit: group.culprit,
      count: group.count,
      userCount: group.userCount,
      firstSeen: group.firstSeen,
      lastSeen: group.lastSeen,
      projectSlug: project.slug,
      eventId: event?.id,
      currentTab,
      ...(distributionsTagKey ? {tagKey: distributionsTagKey} : {}),
    },
    {isLoading: isContextLoading}
  );

  const isDisplayingEventDetails = currentTab === Tab.DETAILS;

  if (redirectToAutofixTab) {
    return (
      <Navigate
        replace
        to={legacyLocationDescriptorToTo(
          makeSeerLocation({
            organization,
            groupId: group.id,
            action: seerRedirectQuery.seerDrawerAction ?? undefined,
            query: location.query,
          })
        )}
      />
    );
  }

  return (
    <GroupDetailsLayout group={group} event={event ?? undefined} project={project}>
      {isDisplayingEventDetails ? (
        // The router displays a loading indicator when switching to any of these tabs
        // Avoid lazy loading spinner by force rendering the GroupEventDetails component
        <GroupEventDetails />
      ) : (
        children
      )}
    </GroupDetailsLayout>
  );
}

const GroupDetailsContent = registerLLMContext('issue-detail', GroupDetailsContentInner);

interface GroupDetailsPageContentProps extends FetchGroupDetailsState {
  children: React.ReactNode;
}

function GroupDetailsPageContent(props: GroupDetailsPageContentProps) {
  const projectSlug = props.group?.project?.slug;
  const organization = useOrganization();
  const {
    projects,
    initiallyLoaded: projectsLoaded,
    fetchError: errorFetchingProjects,
  } = useProjects({slugs: projectSlug ? [projectSlug] : []});

  // Preload detailed project data for highlighted data section
  useDetailedProject(
    {orgSlug: organization.slug, projectSlug: projectSlug ?? ''},
    {enabled: !!projectSlug}
  );

  const {data: assistantData} = useAssistant();
  const isIssueDetailsTourCompleted = useMemo(() => {
    const issueDetailsTourData = assistantData?.find(
      item => item.guide === ISSUE_DETAILS_TOUR_GUIDE_KEY
    );

    // Prevent tour from showing until assistant data is loaded
    return issueDetailsTourData?.seen ?? true;
  }, [assistantData]);

  const project = projects.find(({slug}) => slug === projectSlug);
  const projectWithFallback = project ?? projects[0];

  useEffect(() => {
    if (props.group && projectsLoaded && !project) {
      Sentry.withScope(scope => {
        const projectIds = projects.map(item => item.id);
        scope.setContext('missingProject', {
          projectId: props.group?.project.id,
          availableProjects: projectIds,
        });
        scope.setFingerprint(['group-details-project-not-found']);
        Sentry.captureException(new Error('Project not found'));
      });
    }
  }, [props.group, project, projects, projectsLoaded]);

  if (props.error) {
    return (
      <GroupDetailsContentError errorType={props.errorType} onRetry={props.refetchData} />
    );
  }

  if (errorFetchingProjects) {
    return <GroupLoadingError message={t('Error loading the specified project')} />;
  }

  if (projectSlug && !errorFetchingProjects && projectsLoaded && !projectWithFallback) {
    return (
      <GroupLoadingError message={t('The project %s does not exist', projectSlug)} />
    );
  }

  if (!projectsLoaded || !projectWithFallback || !props.group) {
    return <LoadingIndicator />;
  }

  return (
    <GroupDataContextProvider group={props.group} project={projectWithFallback}>
      <TourContextProvider<IssueDetailsTour>
        tourKey={ISSUE_DETAILS_TOUR_GUIDE_KEY}
        isCompleted={isIssueDetailsTourCompleted}
        orderedStepIds={ORDERED_ISSUE_DETAILS_TOUR}
        TourContext={IssueDetailsTourContext}
      >
        <IssueDetailsTourModal />
        <GroupDetailsContent
          key={props.group.id}
          project={projectWithFallback}
          group={props.group}
          event={props.event}
          isContextLoading={props.loadingGroup || props.loadingEvent}
        >
          {props.children}
        </GroupDetailsContent>
      </TourContextProvider>
    </GroupDataContextProvider>
  );
}

function GroupDetails() {
  const organization = useOrganization();
  const {group, ...fetchGroupDetailsProps} = useFetchGroupDetails();

  const getGroupDetailsTitle = () => {
    const defaultTitle = 'Sentry';

    if (!group) {
      return defaultTitle;
    }

    const title = stripAnsi(getTitle(group).title ?? '');
    const message = stripAnsi(getMessage(group) ?? '');

    const eventDetails = `${organization.slug} — ${group.project.slug}`;

    if (title && message) {
      return `${title}: ${message} — ${eventDetails}`;
    }

    return `${title || message || defaultTitle} — ${eventDetails}`;
  };

  const config = group && getConfigForIssueType(group, group.project);

  return (
    <SentryDocumentTitle noSuffix title={getGroupDetailsTitle()}>
      <PageFiltersContainer
        skipLoadLastUsed
        forceProject={group?.project}
        shouldForceProject
      >
        {config?.showFeedbackWidget && <FloatingFeedbackButton />}
        <GroupDetailsPageContent {...fetchGroupDetailsProps} group={group}>
          <Outlet />
        </GroupDetailsPageContent>
      </PageFiltersContainer>
    </SentryDocumentTitle>
  );
}

function GroupDetailsContainer() {
  const params = useParams<{groupId: string}>();

  return (
    <GroupIdProvider groupId={params.groupId}>
      <GroupDetails />
    </GroupIdProvider>
  );
}

export default Sentry.withProfiler(GroupDetailsContainer);

function GroupLoadingError(props: React.ComponentProps<typeof LoadingError>) {
  return (
    <Container padding="xl">
      <LoadingError {...props} />
    </Container>
  );
}
