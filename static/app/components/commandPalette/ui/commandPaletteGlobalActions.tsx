import {useMemo} from 'react';
import {SentryGlobalSearch} from '@sentry-internal/global-search';
import {IconAdd} from '@sentry/icons/add';
import {IconAllProjects} from '@sentry/icons/allProjects';
import {IconBuilding} from '@sentry/icons/building';
import {IconCompass} from '@sentry/icons/compass';
import {IconDashboard} from '@sentry/icons/dashboard';
import {IconDiscord} from '@sentry/icons/discord';
import {IconDocs} from '@sentry/icons/docs';
import {IconFlag} from '@sentry/icons/flag';
import {IconGithub} from '@sentry/icons/github';
import {IconGraph} from '@sentry/icons/graph';
import {IconGroup} from '@sentry/icons/group';
import {IconIssues} from '@sentry/icons/issues';
import {IconList} from '@sentry/icons/list';
import {IconLock} from '@sentry/icons/lock';
import {IconOpen} from '@sentry/icons/open';
import {IconPlay} from '@sentry/icons/play';
import {IconSearch} from '@sentry/icons/search';
import {IconSeer} from '@sentry/icons/seer';
import {IconSettings} from '@sentry/icons/settings';
import {IconSiren} from '@sentry/icons/siren';
import {IconStar} from '@sentry/icons/star';
import {IconSubscribed} from '@sentry/icons/subscribed';
import {IconUser} from '@sentry/icons/user';
import * as Sentry from '@sentry/react';
import {skipToken, useMutation, useQuery} from '@tanstack/react-query';
import DOMPurify from 'dompurify';
import {useQueryState} from 'nuqs';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {
  OrganizationAvatar,
  ProjectAvatar,
  TeamAvatar,
  UserAvatar,
} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';

import {openInviteMembersModal} from 'sentry/actionCreators/modal';
import {openSudo} from 'sentry/actionCreators/sudoModal';
import {cmdkQueryOptions} from 'sentry/components/commandPalette/types';
import type {CommandPaletteAction} from 'sentry/components/commandPalette/types';
import {Override} from 'sentry/components/override';
import {
  DSN_PATTERN,
  getDsnNavTargets,
} from 'sentry/components/search/sources/dsnLookupUtils';
import type {DsnLookupResponse} from 'sentry/components/search/sources/dsnLookupUtils';
import {DEPLOY_PREVIEW_CONFIG, NODE_ENV} from 'sentry/constants';
import {t, toggleLocaleDebug} from 'sentry/locale';
import {ConfigStore} from 'sentry/stores/configStore';
import {OrganizationsStore} from 'sentry/stores/organizationsStore';
import type {EventIdResponse} from 'sentry/types/event';
import type {ShortIdResponse} from 'sentry/types/group';
import type {Member, Team} from 'sentry/types/organization';
import type {AvatarProject, Project} from 'sentry/types/project';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {dashboardsApiOptions} from 'sentry/utils/dashboards/dashboardsApiOptions';
import {isDemoModeActive} from 'sentry/utils/demoMode';
import {isActiveSuperuser} from 'sentry/utils/isActiveSuperuser';
import {localStorageWrapper} from 'sentry/utils/localStorage';
import {useOrganizationSwitcher} from 'sentry/utils/organization/useOrganizationSwitcher';
import {sortProjects} from 'sentry/utils/project/sortProjects';
import {fetchMutation} from 'sentry/utils/queryClient';
import {pageFilterParsers} from 'sentry/utils/url/pageFilterParsers';
import {copyToClipboard} from 'sentry/utils/useCopyToClipboard';
import {useIsSentryEmployee} from 'sentry/utils/useIsSentryEmployee';
import {useLocation} from 'sentry/utils/useLocation';
import {useUserOptionsMutationOptions} from 'sentry/utils/useMutateUserOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {useProjects} from 'sentry/utils/useProjects';
import {useUser} from 'sentry/utils/useUser';
import {useGetStarredDashboards} from 'sentry/views/dashboards/hooks/useGetStarredDashboards';
import {DEFAULT_PREBUILT_SORT} from 'sentry/views/dashboards/manage/settings';
import {DashboardFilter} from 'sentry/views/dashboards/types';
import {EXPLORE_AGENTS_SUB_PATH} from 'sentry/views/explore/conversations/settings';
import {
  getSavedQueryKey,
  MAX_STARRED_SAVED_QUERIES_IN_NAV,
  useGetSavedQueries,
} from 'sentry/views/explore/hooks/useGetSavedQueries';
import {getSavedQueryTraceItemUrl} from 'sentry/views/explore/utils';
import {makeFeedbackPathname} from 'sentry/views/feedback/pathnames';
import {AGENTS_LANDING_SUB_PATH} from 'sentry/views/insights/pages/agents/settings';
import {BACKEND_LANDING_SUB_PATH} from 'sentry/views/insights/pages/backend/settings';
import {FRONTEND_LANDING_SUB_PATH} from 'sentry/views/insights/pages/frontend/settings';
import {MCP_LANDING_SUB_PATH} from 'sentry/views/insights/pages/mcp/settings';
import {MOBILE_LANDING_SUB_PATH} from 'sentry/views/insights/pages/mobile/settings';
import {ISSUE_TAXONOMY_CONFIG} from 'sentry/views/issueList/taxonomies';
import {useStarredIssueViews} from 'sentry/views/navigation/secondary/sections/issues/issueViews/useStarredIssueViews';
import {makeProjectsPathname} from 'sentry/views/projects/pathname';
import {
  toggleXRayMode,
  useXRayModeEnabled,
} from 'sentry/views/seerExplorer/xray/xrayModeStore';
import {DARK_VARIANTS, THEME_OPTIONS} from 'sentry/views/settings/account/themeOptions';
import {
  getUserNavigationConfiguration,
  getUserOrgNavigationConfiguration,
} from 'sentry/views/settings/organization/userOrgNavigationConfiguration';
import {getNavigationConfiguration} from 'sentry/views/settings/project/navigationConfiguration';
import {PROJECT_SETTINGS_ICONS} from 'sentry/views/settings/project/projectSettingsCommandPaletteActions';
import {
  getSettingsScopeIcon,
  getSettingsScopeTitle,
} from 'sentry/views/settings/settingsScope';
import type {
  NavigationGroupProps,
  NavigationItem,
  NavigationSection,
} from 'sentry/views/settings/types';
import {useSettingsV3} from 'sentry/views/settings/useSettingsV3';

/**
 * Returns true if a settings navigation item should be shown in cmd+k.
 * Items with `show: false` or a `show` function returning `false` are hidden.
 */
export function isNavItemVisible(
  item: Pick<NavigationItem, 'show'>,
  context: NavigationGroupProps
): boolean {
  if (item.show === undefined) {
    return true;
  }
  return typeof item.show === 'function' ? item.show(context) : item.show;
}
import {toast} from '@sentry/scraps/toast';

import {useNotificationPermission} from 'sentry/serviceWorker/client/useNotificationPermission';

import {CMDKAction} from './cmdk';
import {CommandPaletteSlot} from './commandPaletteSlot';
import {useCommandPaletteState} from './commandPaletteStateContext';
import {FeatureFlagCommandPaletteActions} from './featureFlagCommandPaletteActions';

const DSN_ICONS: React.ReactElement[] = [
  <IconIssues key="issues" />,
  <IconSettings key="settings" />,
  <IconList key="list" />,
];

const helpSearch = new SentryGlobalSearch(['docs', 'develop']);
const EVENT_ID_PATTERN =
  /^(?:[A-Fa-f0-9]{32}|[A-Fa-f0-9]{8}(?:-[A-Fa-f0-9]{4}){3}-[A-Fa-f0-9]{12})$/;
const SHORT_ID_PATTERN = /^[A-Za-z][\w-]*-\w{3,}$/;

function renderAsyncResult(item: CommandPaletteAction, index: number) {
  if ('to' in item) {
    return <CMDKAction key={index} {...item} />;
  }
  if ('onAction' in item) {
    return <CMDKAction key={index} {...item} />;
  }
  return null;
}

type ResolvedIdentifier =
  | (ShortIdResponse & {kind: 'issue'; project: AvatarProject; details?: string})
  | (EventIdResponse & {kind: 'event'; project: AvatarProject; details?: string});

function ResolvedIdentifierCommandPaletteAction() {
  const organization = useOrganization();
  const {projects} = useProjects();
  const {query} = useCommandPaletteState();
  const isEventId = EVENT_ID_PATTERN.test(query);
  const isShortId = SHORT_ID_PATTERN.test(query) && !isEventId;

  const {data: shortIdLookup} = useQuery({
    ...apiOptions.as<ShortIdResponse>()(
      '/organizations/$organizationIdOrSlug/shortids/$issueId/',
      {
        path: isShortId
          ? {organizationIdOrSlug: organization.slug, issueId: query}
          : skipToken,
        staleTime: 30_000,
      }
    ),
    retry: false,
    meta: {cmdk: true},
  });

  const {data: eventIdLookup} = useQuery({
    ...apiOptions.as<EventIdResponse>()(
      '/organizations/$organizationIdOrSlug/eventids/$eventId/',
      {
        path: isEventId
          ? {organizationIdOrSlug: organization.slug, eventId: query}
          : skipToken,
        staleTime: 30_000,
      }
    ),
    retry: false,
    meta: {cmdk: true},
  });

  const data = useMemo<ResolvedIdentifier | null>(() => {
    if (isShortId && shortIdLookup) {
      const project =
        projects.find(p => p.slug === shortIdLookup.projectSlug) ??
        shortIdLookup.group.project;
      return {
        details: shortIdLookup.group.metadata?.value,
        kind: 'issue',
        project,
        ...shortIdLookup,
      };
    }
    if (isEventId && eventIdLookup) {
      const project = projects.find(p => p.slug === eventIdLookup.projectSlug) ?? {
        slug: eventIdLookup.projectSlug,
      };
      return {
        details: eventIdLookup.event.metadata?.value,
        kind: 'event',
        project,
        ...eventIdLookup,
      };
    }
    return null;
  }, [isShortId, isEventId, shortIdLookup, eventIdLookup, projects]);

  if (!data) {
    return null;
  }

  return (
    <CMDKAction
      display={{
        label:
          data.kind === 'event'
            ? t('Event %s', data.eventId)
            : t('Issue %s', data.shortId),
        details: data.details,
        icon: <ProjectAvatar project={data.project} size={16} />,
      }}
    >
      {data.kind === 'event' && (
        <CMDKAction
          display={{label: t('Go to event')}}
          to={`/organizations/${organization.slug}/issues/${data.groupId}/events/${data.eventId}/`}
        />
      )}
      <CMDKAction
        display={{label: t('Go to issue')}}
        to={`/organizations/${organization.slug}/issues/${data.groupId}/`}
      />
    </CMDKAction>
  );
}

/**
 * Opens the session replay recording the current browser session (in
 * Sentry's own org) and copies its link, so it can be shared in a bug report.
 */
async function openCurrentReplay() {
  const replay = Sentry.getReplay();
  if (!replay) {
    toast.error(t('Session Replay is not enabled for this session'));
    return;
  }

  // Upgrades a buffered replay to a session replay (keeping its id) so the
  // link resolves, or starts recording if nothing is recording yet.
  const flushed = replay.flush();

  // Only wait when there's no id yet (a buffered replay already has one), so
  // window.open stays within the user gesture and isn't popup-blocked.
  let replayId = replay.getReplayId();
  if (!replayId) {
    await flushed;
    replayId = replay.getReplayId();
  }
  if (!replayId) {
    toast.error(t('No replay is currently recording'));
    return;
  }

  const url = `https://sentry.sentry.io/explore/replays/${replayId}/`;
  // Copy first: the new tab takes focus, and the clipboard rejects writes from
  // an unfocused document.
  copyToClipboard(url, {successMessage: t('Copied replay link to clipboard')});
  window.open(url, '_blank', 'noreferrer');
}

/**
 * Registers globally-available actions into the CMDK collection via JSX.
 * Must be mounted inside CMDKProvider (which requires CommandPaletteStateProvider).
 */
export function GlobalCommandPaletteActions() {
  const organization = useOrganization();
  const {switchTo} = useOrganizationSwitcher();
  const user = useUser();
  const isSentryEmployee = useIsSentryEmployee();
  const {projects} = useProjects();
  const organizations = useStore(OrganizationsStore, state => state.organizations);
  const {isSelfHosted, singleOrganization} = useStore(
    ConfigStore,
    useShallow(state => ({
      isSelfHosted: state.isSelfHosted,
      singleOrganization: state.singleOrganization,
    }))
  );
  const settingsV3 = useSettingsV3();
  const params = useParams();
  const location = useLocation();
  const {mutateAsync: mutateUserOptions} = useMutation(useUserOptionsMutationOptions());
  const {starredViews} = useStarredIssueViews();
  const {data: starredDashboards = []} = useGetStarredDashboards();
  const {mutate: exitSuperuser} = useMutation({
    mutationFn: () =>
      fetchMutation({url: getApiUrl('/auth/superuser/'), method: 'DELETE'}),
    onSuccess: () => window.location.reload(),
  });

  const {data: starredSavedQueries = []} = useGetSavedQueries({
    starred: true,
    perPage: MAX_STARRED_SAVED_QUERIES_IN_NAV,
  });

  const [queryProjectIdList] = useQueryState('project', pageFilterParsers.project);
  const queryProjectIds = new Set(queryProjectIdList);
  const currentProjects = params.projectId
    ? projects.filter(p => p.slug === params.projectId)
    : projects.filter(p => queryProjectIds.has(p.id));
  const currentProjectSlugs = new Set(currentProjects.map(p => p.slug));
  // Included in project picker query keys so starring/unstarring a project
  // reorders the cached list.
  const bookmarkedProjectSlugs = projects
    .filter(p => p.isBookmarked)
    .map(p => p.slug)
    .join(',');
  const visibleProjectSettingsNavItems = useMemo(() => {
    const context: Omit<NavigationGroupProps, 'items' | 'name' | 'id'> = {
      access: new Set(organization.access),
      features: new Set(organization.features),
      organization,
    };
    return getNavigationConfiguration({organization, settingsV3})
      .flatMap(section =>
        section.items.filter(navItem =>
          isNavItemVisible(navItem, {...context, ...section})
        )
      )
      .sort((a, b) => a.title.localeCompare(b.title));
  }, [organization, settingsV3]);

  const {visibleOrgSettingsNavItems, visibleAccountSettingsNavItems} = useMemo(() => {
    const context: Omit<NavigationGroupProps, 'items' | 'name' | 'id'> = {
      access: new Set(organization.access),
      features: new Set(organization.features),
      isSelfHosted,
      organization,
    };
    const getVisibleItems = (sections: NavigationSection[]) =>
      sections
        .flatMap(section =>
          section.items.filter(navItem =>
            isNavItemVisible(navItem, {...context, ...section})
          )
        )
        .sort((a, b) => a.title.localeCompare(b.title));

    return {
      visibleOrgSettingsNavItems: getVisibleItems(
        getUserOrgNavigationConfiguration({settingsV3})
      ),
      // With settings-v3, account pages leave the organization settings for
      // their own scope, so they get their own group here too.
      visibleAccountSettingsNavItems: settingsV3
        ? getVisibleItems(getUserNavigationConfiguration({settingsV3}))
        : [],
    };
  }, [organization, isSelfHosted, settingsV3]);

  const prefix = `/organizations/${organization.slug}`;
  const hasInsightsRollout = organization.features.includes(
    'insights-to-dashboards-ui-rollout'
  );
  const hasPrebuiltDashboards = organization.features.includes(
    'dashboards-prebuilt-insights-dashboards'
  );

  const {supportsNotifications, permission, askNotificationPermission} =
    useNotificationPermission();
  const xrayModeEnabled = useXRayModeEnabled();

  const hasThemeVariants = organization.features.includes('theme-variants');
  const hasSeerXray = organization.features.includes('seer-xray');
  const colorSchemeLabel =
    THEME_OPTIONS.find(option => option.value === user.options.theme)?.label ?? '';
  const darkVariantLabel =
    DARK_VARIANTS.find(
      variant => variant.value === (user.options.themeVariantDark ?? 'default')
    )?.label ?? '';
  return (
    <CommandPaletteSlot name="global">
      <CMDKAction display={{label: t('Go to...')}}>
        <CMDKAction display={{label: t('Issues'), icon: <IconIssues />}} limit={4}>
          <CMDKAction
            display={{label: t('Feed')}}
            keywords={[t('issues')]}
            to={`${prefix}/issues/`}
          />
          {Object.values(ISSUE_TAXONOMY_CONFIG)
            .filter(
              ({featureFlags}) =>
                !featureFlags ||
                featureFlags.some(feature => organization.features.includes(feature))
            )
            .map(config => (
              <CMDKAction
                key={config.key}
                display={{label: config.label}}
                to={`${prefix}/issues/${config.key}/`}
              />
            ))}
          <CMDKAction
            display={{label: t('Feedback')}}
            to={makeFeedbackPathname({path: '/', organization})}
          />
          <CMDKAction display={{label: t('All Views')}} to={`${prefix}/issues/views/`} />
          {starredViews.map(starredView => (
            <CMDKAction
              key={starredView.id}
              display={{label: starredView.label, icon: <IconStar />}}
              to={`${prefix}/issues/views/${starredView.id}/`}
            />
          ))}
          <CMDKAction display={{label: t('Autofix')}}>
            <CMDKAction
              display={{label: t('Recently Run')}}
              to={`${prefix}/issues/autofix/recent/`}
            />
          </CMDKAction>
        </CMDKAction>

        <CMDKAction display={{label: t('Explore'), icon: <IconCompass />}} limit={4}>
          <CMDKAction
            display={{label: t('Traces')}}
            keywords={[t('spans'), t('trace explorer')]}
            to={`${prefix}/explore/traces/`}
          />
          {organization.features.includes('ourlogs-enabled') && (
            <CMDKAction display={{label: t('Logs')}} to={`${prefix}/explore/logs/`} />
          )}
          {organization.features.includes('tracemetrics-enabled') && (
            <CMDKAction
              display={{label: t('Application Metrics')}}
              to={`${prefix}/explore/metrics/`}
            />
          )}
          {/* TODO(nikki): I removed the errors on eap UI here so it wouldn't get confused with discover errors, add it back before launch */}
          <CMDKAction display={{label: t('Errors')}} to={`${prefix}/explore/errors/`} />
          {organization.features.includes('profiling') && (
            <CMDKAction
              display={{label: t('Profiles')}}
              keywords={[t('profiling')]}
              to={`${prefix}/explore/profiles/`}
            />
          )}
          {organization.features.includes('session-replay-ui') && (
            <CMDKAction
              display={{label: t('Replays')}}
              keywords={[t('rum'), t('session replay')]}
              to={`${prefix}/explore/replays/`}
            />
          )}
          <CMDKAction
            display={{label: t('Releases')}}
            keywords={[t('release health')]}
            to={`${prefix}/explore/releases/`}
          />
          <CMDKAction
            display={{label: t('Agents')}}
            to={`${prefix}/explore/${EXPLORE_AGENTS_SUB_PATH}/?referrer=cmdk`}
          />
          <CMDKAction
            display={{label: t('Saved Queries')}}
            to={`${prefix}/explore/saved-queries/`}
          />
          {starredSavedQueries.map(query => (
            <CMDKAction
              key={getSavedQueryKey(query)}
              display={{label: query.name, icon: <IconStar />}}
              to={getSavedQueryTraceItemUrl({savedQuery: query, organization})}
            />
          ))}
        </CMDKAction>

        <CMDKAction display={{label: t('Dashboards'), icon: <IconDashboard />}}>
          <CMDKAction
            display={{label: t('All Dashboards')}}
            to={`${prefix}/dashboards/`}
          />
          {hasPrebuiltDashboards && (
            <CMDKAction
              display={{label: t('Sentry Built')}}
              to={`${prefix}/dashboards/?filter=${DashboardFilter.ONLY_PREBUILT}&sort=${DEFAULT_PREBUILT_SORT}`}
            />
          )}
          {starredDashboards.length > 0 && (
            <CMDKAction
              display={{label: t('Starred Dashboards'), icon: <IconStar />}}
              keywords={[t('bookmarked'), t('favorites')]}
            >
              {starredDashboards.map(dashboard => (
                <CMDKAction
                  key={dashboard.id}
                  display={{label: dashboard.title, icon: <IconStar />}}
                  to={`${prefix}/dashboard/${dashboard.id}/`}
                />
              ))}
            </CMDKAction>
          )}
          <CMDKAction
            display={{label: t('Search Dashboards'), icon: <IconSearch />}}
            prompt={t('Search for a dashboard...')}
            limit={5}
            resource={query =>
              cmdkQueryOptions({
                ...dashboardsApiOptions(organization, {query: {query, per_page: 20}}),
                enabled: query.length >= 1,
                select: data =>
                  data.json.map(dashboard => ({
                    display: {
                      label: dashboard.title,
                      icon: dashboard.isFavorited ? <IconStar /> : <IconDashboard />,
                    },
                    keywords: [dashboard.title],
                    to: `${prefix}/dashboard/${dashboard.id}/`,
                  })),
              })
            }
          >
            {data => data.map((item, i) => renderAsyncResult(item, i))}
          </CMDKAction>
        </CMDKAction>

        {/* Hide the Insights section once the insights-to-dashboards migration
            is active; Crons and Uptime now live under the Monitors section. */}
        {!hasInsightsRollout && (
          <CMDKAction
            display={{label: t('Insights'), icon: <IconGraph type="area" />}}
            limit={4}
          >
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('Frontend')}}
                keywords={[t('apdex'), t('web vitals'), t('performance score')]}
                to={`${prefix}/insights/${FRONTEND_LANDING_SUB_PATH}/`}
              />
            )}
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('Backend')}}
                to={`${prefix}/insights/${BACKEND_LANDING_SUB_PATH}/`}
              />
            )}
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('Mobile')}}
                to={`${prefix}/insights/${MOBILE_LANDING_SUB_PATH}/`}
              />
            )}
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('Agents')}}
                to={`${prefix}/insights/${AGENTS_LANDING_SUB_PATH}/`}
              />
            )}
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('MCP')}}
                to={`${prefix}/insights/${MCP_LANDING_SUB_PATH}/`}
              />
            )}
            {!hasInsightsRollout && (
              <CMDKAction
                display={{label: t('Projects')}}
                to={`${prefix}/insights/projects/`}
              />
            )}
          </CMDKAction>
        )}

        <CMDKAction display={{label: t('Monitors'), icon: <IconSiren />}} limit={4}>
          <CMDKAction display={{label: t('All Monitors')}} to={`${prefix}/monitors/`} />
          <CMDKAction
            display={{label: t('My Monitors')}}
            to={`${prefix}/monitors/my-monitors/`}
          />
          <CMDKAction display={{label: t('Error')}} to={`${prefix}/monitors/errors/`} />
          <CMDKAction display={{label: t('Metric')}} to={`${prefix}/monitors/metrics/`} />
          <CMDKAction
            display={{label: t('Cron')}}
            keywords={[t('jobs'), t('cron jobs')]}
            to={`${prefix}/monitors/crons/`}
          />
          {organization.features.includes('uptime') && (
            <CMDKAction
              display={{label: t('Uptime')}}
              keywords={[t('uptime monitors'), t('monitors')]}
              to={`${prefix}/monitors/uptime/`}
            />
          )}
          {organization.features.includes('preprod-size-monitors-frontend') && (
            <CMDKAction
              display={{label: t('Mobile Build')}}
              to={`${prefix}/monitors/mobile-builds/`}
            />
          )}
          <CMDKAction
            display={{label: t('Alerts')}}
            keywords={[t('alert rules'), t('issue alert')]}
            to={`${prefix}/monitors/alerts/`}
          />
        </CMDKAction>

        <CMDKAction
          display={{
            label: settingsV3 ? getSettingsScopeTitle('org') : t('Settings'),
            icon: settingsV3 ? getSettingsScopeIcon('org') : <IconSettings />,
          }}
          limit={4}
        >
          {visibleOrgSettingsNavItems.map(item => (
            <CMDKAction
              key={item.path}
              display={{label: item.title, icon: item.icon}}
              keywords={item.keywords}
              to={item.path}
            />
          ))}
          <Override name="cmdk:global-settings-actions" />
        </CMDKAction>

        {settingsV3 && (
          <CMDKAction
            display={{
              label: getSettingsScopeTitle('account'),
              icon: getSettingsScopeIcon('account'),
            }}
            limit={4}
          >
            {visibleAccountSettingsNavItems.map(item => (
              <CMDKAction
                key={item.path}
                display={{label: item.title, icon: item.icon}}
                keywords={item.keywords}
                to={item.path}
              />
            ))}
          </CMDKAction>
        )}

        <CMDKAction
          display={{label: t('Projects'), icon: <IconAllProjects />}}
          to={makeProjectsPathname({path: '/', organization})}
        />

        {!singleOrganization && !isDemoModeActive() && (
          <CMDKAction
            display={{label: t('Switch Organization'), icon: <IconBuilding />}}
            keywords={[t('organization'), t('change'), t('change organization')]}
            prompt={t('Select an organization...')}
            resource={(_query, {state}) =>
              // organization.slug and the org slugs list are the meaningful cache keys;
              // including the full objects would be too costly to serialize.
              // eslint-disable-next-line @tanstack/query/exhaustive-deps
              cmdkQueryOptions({
                queryKey: [
                  'switch-organization',
                  organization.slug,
                  organizations.map(org => org.slug).join(','),
                  location.pathname,
                ],
                queryFn: () => {
                  const navigateToOrg = (org: (typeof organizations)[number]) => {
                    const newPath = location.pathname
                      .replace(
                        `/organizations/${organization.slug}/`,
                        `/organizations/${org.slug}/`
                      )
                      .replace(
                        `/settings/${organization.slug}/`,
                        `/settings/${org.slug}/`
                      );
                    switchTo(org, newPath);
                  };

                  return [
                    {
                      display: {
                        label: organization.name,
                        icon: (
                          <OrganizationAvatar organization={organization} size={16} />
                        ),
                        trailingItem: <Tag variant="muted">{t('Current')}</Tag>,
                      },
                      onAction: () => navigateToOrg(organization),
                    },
                    ...organizations
                      .filter(org => org.slug !== organization.slug)
                      .sort((a, b) => a.name.localeCompare(b.name))
                      .map(org => ({
                        display: {
                          label: org.name,
                          icon: <OrganizationAvatar organization={org} size={16} />,
                        },
                        onAction: () => navigateToOrg(org),
                      })),
                  ];
                },
                enabled: state === 'selected',
                staleTime: Infinity,
              })
            }
          />
        )}

        <CMDKAction
          display={{
            label: getSettingsScopeTitle('project'),
            icon: settingsV3 ? getSettingsScopeIcon('project') : <IconSettings />,
          }}
          limit={4}
        >
          {currentProjects.map(project => (
            <CMDKAction
              key={`current-dsn-${project.slug}`}
              display={{
                label: t('Client Keys (DSN) - %s', project.slug),
                icon: <ProjectAvatar project={project} size={16} />,
                trailingItem: <Tag variant="muted">{t('Current')}</Tag>,
              }}
              keywords={[
                t('dsn'),
                t('client keys'),
                t('dsn key'),
                'SENTRY_DSN',
                'Sentry DSN',
                'NEXT_PUBLIC_SENTRY_DSN',
                project.slug,
              ]}
              to={`/settings/${organization.slug}/projects/${project.slug}/keys/`}
            />
          ))}
          {visibleProjectSettingsNavItems.map(navItem => {
            const suffix = navItem.path.replace(
              '/settings/:orgId/projects/:projectId/',
              ''
            );
            return (
              <CMDKAction
                key={navItem.path}
                display={{label: navItem.title, icon: PROJECT_SETTINGS_ICONS[suffix]}}
                keywords={navItem.keywords}
                prompt={t('Select a project...')}
                limit={4}
                resource={(_query, {state}) =>
                  // `projects` is intentionally omitted from the queryKey:
                  // TanStack serializes the entire key for cache lookups, and
                  // including the full projects array would be too costly —
                  // some orgs have thousands of projects.
                  // `params.projectId`/`queryProjectIds` bust the cache when
                  // the active project changes (affects "Current" tag display).
                  cmdkQueryOptions({
                    queryKey: [
                      'project-settings',
                      organization.slug,
                      suffix,
                      params.projectId ?? [...queryProjectIds].join(','),
                      bookmarkedProjectSlugs,
                    ],
                    queryFn: () => {
                      const sorted = [
                        ...sortProjects(
                          projects.filter(p => currentProjectSlugs.has(p.slug))
                        ),
                        ...sortProjects(
                          projects.filter(p => !currentProjectSlugs.has(p.slug))
                        ),
                      ];
                      return sorted.map(project => ({
                        display: {
                          label: project.slug,
                          icon: <ProjectAvatar project={project} size={16} />,
                          trailingItem: currentProjectSlugs.has(project.slug) ? (
                            <Tag variant="muted">{t('Current')}</Tag>
                          ) : undefined,
                        },
                        to: `/settings/${organization.slug}/projects/${project.slug}/${suffix}`,
                      }));
                    },
                    enabled: state === 'selected',
                    staleTime: Infinity,
                  })
                }
              />
            );
          })}
        </CMDKAction>
      </CMDKAction>

      {user.isStaff && (
        <CMDKAction display={{label: t('Admin')}}>
          <FeatureFlagCommandPaletteActions />
          <CMDKAction
            display={{label: t('Open _admin'), icon: <IconOpen />}}
            keywords={[t('superuser')]}
            onAction={() => window.open('/_admin/', '_blank', 'noreferrer')}
          />
          <CMDKAction
            display={{
              label: t('Open %s in _admin', organization.name),
              icon: <IconOpen />,
            }}
            keywords={[t('superuser')]}
            onAction={() =>
              window.open(
                `/_admin/customers/${organization.slug}/`,
                '_blank',
                'noreferrer'
              )
            }
          />
          {!isActiveSuperuser() && (
            <CMDKAction
              display={{label: t('Open Superuser Modal'), icon: <IconLock locked />}}
              keywords={[t('superuser')]}
              onAction={() => openSudo({accessMode: 'superuser'})}
            />
          )}
          {isActiveSuperuser() && (
            <CMDKAction
              display={{label: t('Exit Superuser'), icon: <IconLock />}}
              keywords={[t('superuser')]}
              onAction={() => exitSuperuser()}
            />
          )}
        </CMDKAction>
      )}

      <CMDKAction display={{label: t('Add')}}>
        <CMDKAction
          display={{label: t('Create Dashboard'), icon: <IconAdd />}}
          keywords={[t('add dashboard')]}
          to={`${prefix}/dashboards/new/`}
        />
        <CMDKAction
          display={{label: t('Create Alert'), icon: <IconAdd />}}
          keywords={[t('add alert'), t('alert rules'), t('issue alert')]}
          to={`${prefix}/monitors/alerts/new/`}
        />
        <CMDKAction
          display={{label: t('Create Project'), icon: <IconAdd />}}
          keywords={[t('add project')]}
          to={`${prefix}/projects/new/`}
        />
        <CMDKAction
          display={{label: t('Invite Members'), icon: <IconUser />}}
          keywords={[
            t('team invite'),
            t('add user'),
            t('add member'),
            t('manage members'),
            t('team members'),
          ]}
          onAction={openInviteMembersModal}
        />
      </CMDKAction>

      <CMDKAction
        display={{label: t('DSN')}}
        keywords={[t('client keys'), t('sentry dsn')]}
      >
        <CMDKAction
          display={{
            label: t('Reverse DSN lookup'),
            details: t(
              'Paste a DSN into the search bar to find the project it belongs to.'
            ),
            icon: <IconSearch />,
          }}
          prompt={t('Paste a DSN...')}
          resource={query => {
            return cmdkQueryOptions({
              ...apiOptions.as<DsnLookupResponse>()(
                '/organizations/$organizationIdOrSlug/dsn-lookup/',
                {
                  path: {organizationIdOrSlug: organization.slug},
                  query: {dsn: query},
                  staleTime: 30_000,
                }
              ),
              enabled: DSN_PATTERN.test(query),
              select: data =>
                getDsnNavTargets(data.json).map((target, i) => ({
                  to: target.to,
                  display: {
                    label: target.label,
                    details: target.description,
                    icon: DSN_ICONS[i],
                  },
                  keywords: [query],
                })),
            });
          }}
        >
          {data => data.map((item, i) => renderAsyncResult(item, i))}
        </CMDKAction>
      </CMDKAction>

      <ResolvedIdentifierCommandPaletteAction />

      <CMDKAction
        display={{label: t('People'), icon: <IconUser />}}
        keywords={[t('member'), t('user'), t('person'), t('assign')]}
        limit={4}
        resource={query => {
          return cmdkQueryOptions({
            ...apiOptions.as<Member[]>()(
              '/organizations/$organizationIdOrSlug/members/',
              {
                path: {organizationIdOrSlug: organization.slug},
                query: {query},
                staleTime: 30_000,
              }
            ),
            enabled: query.length >= 2,
            select: data =>
              data.json.map(member => ({
                display: {
                  label: member.name || member.email,
                  details: member.name ? member.email : undefined,
                  icon: member.user ? (
                    <UserAvatar user={member.user} size={16} />
                  ) : (
                    <IconUser size="sm" />
                  ),
                },
                keywords: [member.name, member.email].filter(Boolean),
                to: `/settings/${organization.slug}/members/${member.id}/`,
              })),
          });
        }}
      >
        {data => data.map((item, i) => renderAsyncResult(item, i))}
      </CMDKAction>

      <CMDKAction
        display={{label: t('Teams'), icon: <IconGroup />}}
        keywords={[t('team'), t('squad')]}
        limit={4}
        resource={query => {
          const teamQuery = query.startsWith('#') ? query.slice(1) : query;
          return cmdkQueryOptions({
            ...apiOptions.as<Team[]>()('/organizations/$organizationIdOrSlug/teams/', {
              path: {organizationIdOrSlug: organization.slug},
              query: {query: teamQuery},
              staleTime: 30_000,
            }),
            enabled: teamQuery.length >= 1,
            select: data =>
              data.json.map(team => ({
                display: {
                  label: `#${team.slug}`,
                  details: team.name === team.slug ? undefined : team.name,
                  icon: <TeamAvatar team={team} size={16} />,
                },
                keywords: [team.name, team.slug],
                to: `/settings/${organization.slug}/teams/${team.slug}/members/`,
              })),
          });
        }}
      >
        {data => data.map((item, i) => renderAsyncResult(item, i))}
      </CMDKAction>

      <CMDKAction
        display={{label: t('Projects'), icon: <IconAllProjects />}}
        prompt={t('Search for a project...')}
        limit={4}
        resource={query => {
          return cmdkQueryOptions({
            ...apiOptions.as<Project[]>()(
              '/organizations/$organizationIdOrSlug/projects/',
              {
                path: {organizationIdOrSlug: organization.slug},
                query: {query},
                staleTime: 30_000,
              }
            ),
            enabled: query.length >= 1,
            select: data =>
              sortProjects(data.json).map(project => ({
                display: {
                  label: project.slug,
                  icon: <ProjectAvatar project={project} size={16} />,
                },
                keywords: [project.name, project.slug],
                to: makeProjectsPathname({path: `/${project.slug}/`, organization}),
              })),
          });
        }}
      >
        {data => data.map((item, i) => renderAsyncResult(item, i))}
      </CMDKAction>

      <CMDKAction
        display={{label: t('Open Project'), icon: <IconAllProjects />}}
        keywords={[
          t('project'),
          t('switch project'),
          t('go to project'),
          t('subproject'),
        ]}
        prompt={t('Search for a project...')}
        limit={4}
        resource={(_query, {state}) =>
          // `projects` is intentionally omitted from the queryKey:
          // TanStack serializes the entire key for cache lookups, and
          // including the full projects array would be too costly —
          // some orgs have thousands of projects.
          cmdkQueryOptions({
            queryKey: [
              'cmdk-project-nav',
              organization.slug,
              projects.map(p => p.slug).join(','),
              bookmarkedProjectSlugs,
            ],
            queryFn: () =>
              sortProjects(projects).map(project => ({
                display: {
                  label: project.slug,
                  icon: <ProjectAvatar project={project} size={16} />,
                },
                keywords: [project.name, project.slug],
                to: `/organizations/${organization.slug}/issues/?project=${project.id}`,
              })),
            enabled: state === 'selected',
            staleTime: Infinity,
          })
        }
      >
        {data => data.map((item, i) => renderAsyncResult(item, i))}
      </CMDKAction>

      <CMDKAction
        id="cmdk:supplementary:help"
        display={{label: t('Help')}}
        keywords={[t('support'), t('contact')]}
        limit={4}
        resource={query => {
          return cmdkQueryOptions({
            queryKey: ['command-palette-help-search', query, helpSearch],
            queryFn: () =>
              helpSearch.query(
                query,
                {searchAllIndexes: true},
                {analyticsTags: ['source:command-palette']}
              ),
            select: data => {
              const results = [];
              for (const index of data) {
                for (const hit of index.hits) {
                  results.push({
                    display: {
                      label: DOMPurify.sanitize(hit.title ?? '', {ALLOWED_TAGS: []}),
                      details: DOMPurify.sanitize(
                        hit.context?.context1 ?? hit.context?.context2 ?? '',
                        {ALLOWED_TAGS: []}
                      ),
                      icon: <IconDocs />,
                    },
                    keywords: [hit.context?.context1, hit.context?.context2].filter(
                      (v): v is string => typeof v === 'string'
                    ),
                    to: hit.url,
                  });
                }
              }
              return results;
            },
          });
        }}
      >
        <CMDKAction
          display={{label: t('Open Documentation'), icon: <IconDocs />}}
          keywords={['docs', 'documentation']}
          to="https://docs.sentry.io"
        />
        <CMDKAction
          display={{label: t('Join Discord'), icon: <IconDiscord />}}
          to="https://discord.gg/sentry"
        />
        <CMDKAction
          display={{label: t('Open GitHub Repository'), icon: <IconGithub />}}
          to="https://github.com/getsentry/sentry"
        />
        <CMDKAction
          display={{label: t('View Changelog'), icon: <IconOpen />}}
          to="https://sentry.io/changelog/"
        />
      </CMDKAction>

      {hasThemeVariants && (
        <CMDKAction display={{label: t('Appearance')}}>
          <CMDKAction
            display={{
              label: t('Change theme: %s / %s', colorSchemeLabel, darkVariantLabel),
              icon: <IconSettings />,
            }}
            keywords={['theme', 'dark mode', 'light mode']}
          >
            <CMDKAction display={{label: t('Color scheme')}}>
              {THEME_OPTIONS.map(option => (
                <CMDKAction
                  key={option.value}
                  display={{label: option.label}}
                  onAction={async () => {
                    toast.loading(t('Saving…'));
                    await mutateUserOptions({theme: option.value});
                    toast.success(t('Color scheme saved: %s', option.label));
                  }}
                />
              ))}
            </CMDKAction>
            <CMDKAction display={{label: t('Theme variant')}}>
              {DARK_VARIANTS.map(variant => (
                <CMDKAction
                  key={variant.value}
                  display={{label: variant.label}}
                  keywords={['dark theme']}
                  onAction={async () => {
                    toast.loading(t('Saving…'));
                    await mutateUserOptions({themeVariantDark: variant.value});
                    toast.success(t('Theme variant saved: %s', variant.label));
                  }}
                />
              ))}
            </CMDKAction>
          </CMDKAction>
        </CMDKAction>
      )}

      {(!hasThemeVariants || hasSeerXray) && (
        <CMDKAction display={{label: t('Interface')}}>
          {!hasThemeVariants && (
            <CMDKAction
              display={{label: t('Change Color Theme'), icon: <IconSettings />}}
            >
              <CMDKAction
                display={{label: t('System')}}
                keywords={['default theme', 'system theme']}
                onAction={async () => {
                  toast.loading(t('Saving…'));
                  await mutateUserOptions({theme: 'system'});
                  toast.success(t('Theme preference saved: System'));
                }}
              />
              <CMDKAction
                display={{label: t('Light')}}
                keywords={['light mode', 'light theme']}
                onAction={async () => {
                  toast.loading(t('Saving…'));
                  await mutateUserOptions({theme: 'light'});
                  toast.success(t('Theme preference saved: Light'));
                }}
              />
              <CMDKAction
                display={{label: t('Dark')}}
                keywords={['dark mode', 'dark theme']}
                onAction={async () => {
                  toast.loading(t('Saving…'));
                  await mutateUserOptions({theme: 'dark'});
                  toast.success(t('Theme preference saved: Dark'));
                }}
              />
            </CMDKAction>
          )}

          {hasSeerXray && (
            <CMDKAction
              display={{
                label: xrayModeEnabled
                  ? t('Disable Seer XRay Mode')
                  : t('Enable Seer XRay Mode'),
                icon: <IconSeer />,
              }}
              keywords={[
                'xray',
                'x-ray',
                'seer',
                'llm context',
                'debug',
                'inspect',
                'overlay',
              ]}
              onAction={() => toggleXRayMode()}
            />
          )}
        </CMDKAction>
      )}

      {isSentryEmployee && (
        <CMDKAction
          display={{label: t('Open my current replay session'), icon: <IconPlay />}}
          keywords={[t('replay'), t('session'), t('bug'), t('report'), t('share')]}
          onAction={openCurrentReplay}
        />
      )}

      {(NODE_ENV === 'development' || DEPLOY_PREVIEW_CONFIG) && (
        <CMDKAction
          display={{label: t('Open in Production'), icon: <IconOpen />}}
          keywords={['production', 'prod', 'live']}
          onAction={() => {
            window.open(
              `https://${organization.slug}.sentry.io${location.pathname}${location.search}`,
              '_blank',
              'noreferrer'
            );
          }}
        />
      )}

      {NODE_ENV === 'production' && user.isStaff && (
        <CMDKAction
          display={{label: t('Open in Development'), icon: <IconOpen />}}
          keywords={['development', 'dev', 'dev-ui', 'localhost', 'local']}
          onAction={() => {
            window.open(
              `https://${organization.slug}.dev.getsentry.net:7999${location.pathname}${location.search}`,
              '_blank',
              'noreferrer'
            );
          }}
        />
      )}

      {(NODE_ENV === 'development' || user.isStaff) && (
        <CMDKAction
          display={{label: t('Toggle Translation Markers'), icon: <IconFlag />}}
          keywords={['locale', 'debug', 'i18n', 'translation', 'markers']}
          onAction={() => {
            toggleLocaleDebug();
          }}
        />
      )}

      {user.isStaff &&
        (localStorageWrapper.getItem('DEBUG_ANALYTICS') === '1' ? (
          <CMDKAction
            display={{label: 'Disable Analytics Debug Mode', icon: <IconOpen />}}
            keywords={['analytics', 'debug', 'toggle', 'amplitude', 'reload']}
            onAction={() => {
              localStorageWrapper.setItem('DEBUG_ANALYTICS', '0');
            }}
          />
        ) : (
          <CMDKAction
            display={{label: 'Enable Analytics Debug Mode', icon: <IconOpen />}}
            keywords={['analytics', 'debug', 'toggle', 'amplitude', 'reload']}
            onAction={() => {
              localStorageWrapper.setItem('DEBUG_ANALYTICS', '1');
            }}
          />
        ))}

      {user.isStaff &&
        supportsNotifications &&
        (permission === 'granted' ? (
          <CMDKAction
            display={{label: 'Browser Notifications (granted)', icon: <IconSubscribed />}}
            keywords={['notifications', 'browser', 'allow', 'permission', 'toggle']}
            onAction={() => {
              askNotificationPermission();
            }}
          />
        ) : (
          <CMDKAction
            display={{label: 'Allow Browser Notifications', icon: <IconSubscribed />}}
            keywords={['notifications', 'browser', 'allow', 'permission', 'toggle']}
            onAction={() => {
              askNotificationPermission();
            }}
          />
        ))}
    </CommandPaletteSlot>
  );
}
