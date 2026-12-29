import {
  Fragment,
  type PropsWithChildren,
  type RefObject,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {getFocusableTreeWalker} from '@react-aria/focus';
import {useFocusWithin, useHover} from '@react-aria/interactions';
import {mergeProps} from '@react-aria/utils';
import {IconArrow} from '@sentry/icons/arrow';
import {IconCompass} from '@sentry/icons/compass';
import {IconDashboard} from '@sentry/icons/dashboard';
import {IconGraph} from '@sentry/icons/graph';
import {IconIssues} from '@sentry/icons/issues';
import {IconMail} from '@sentry/icons/mail';
import {IconSeer} from '@sentry/icons/seer';
import {IconSettings} from '@sentry/icons/settings';
import {IconSiren} from '@sentry/icons/siren';
import {useQuery} from '@tanstack/react-query';
import {motion, type MotionProps} from 'motion/react';

import {LinkButton} from '@sentry/scraps/button';
import {Stack, Flex} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {SizeProvider} from '@sentry/scraps/sizeContext';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {Override} from 'sentry/components/override';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {sortProjectsByBookmarkAndMembership} from 'sentry/utils/project/sortProjects';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useProjects} from 'sentry/utils/useProjects';
import {getReturnPath} from 'sentry/utils/useReturnPath';
import {useSessionStorage} from 'sentry/utils/useSessionStorage';
import {useSyncedLocalStorageState} from 'sentry/utils/useSyncedLocalStorageState';
import {getClassifiersPath, useClassifiersEnabled} from 'sentry/views/classifiers/utils';
import {getDefaultExploreRoute} from 'sentry/views/explore/utils';
import {inboxUnreadCountApiOptions} from 'sentry/views/inbox/inboxApiOptions';
import {useSavedInboxFilters} from 'sentry/views/inbox/useInboxFilters';
import {
  getInvestigationsPath,
  useInvestigationsEnabled,
} from 'sentry/views/investigations/utils';
import {useLLMContext} from 'sentry/views/seerExplorer/contexts/llmContext';
import {registerLLMContext} from 'sentry/views/seerExplorer/contexts/registerLLMContext';
import {
  getAutomationsPath,
  useAutomationsEnabled,
} from 'sentry/views/seerWorkflows/utils';
import {
  getSettingsScopeIcon,
  type SettingsScope,
} from 'sentry/views/settings/settingsScope';
import {useSettingsScope} from 'sentry/views/settings/useSettingsScope';

import {PrimaryNavigationCommandPalette} from './primary/commandPalette';
import {PrimaryNavigation} from './primary/components';
import {PrimaryNavigationHelpMenu} from './primary/helpMenu';
import {PrimaryNavigationOnboarding} from './primary/onboarding';
import {OrganizationDropdown} from './primary/organizationDropdown';
import {PrimaryNavigationServiceIncidents} from './primary/serviceIncidents';
import {useActivateNavigationGroupOnHover} from './primary/useActivateNavigationGroupOnHover';
import {usePrimaryNavigationPreview} from './primary/usePrimaryNavigationPreview';
import {UserDropdown} from './primary/userDropdown';
import {PrimaryNavigationWhatsNew} from './primary/whatsNew';
import {SecondaryNavigation} from './secondary/components';
import {SecondaryNavigationContent} from './secondary/content';
import {
  NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
  PRIMARY_SIDEBAR_WIDTH,
  SECONDARY_SIDEBAR_WIDTH,
  getSettingsLastProjectKey,
  getSettingsReturnPathKey,
} from './constants';
import {
  NavigationTour,
  NavigationTourElement,
  type NavigationTourElementProps,
  useNavigationTour,
  useNavigationTourModal,
} from './navigationTour';
import {hasSecondaryNavigation, usePrimaryNavigation} from './primaryNavigationContext';
import {useSecondaryNavigation} from './secondaryNavigationContext';
import {useCollapsedNavigation} from './useCollapsedNavigation';
import {useSettingsNavigation} from './useSettingsNavigation';

function NavigationImpl() {
  const organization = useOrganization({allowNull: true});
  const isSettingsNavigation = useSettingsNavigation();
  const {layout, activeGroup, hoverBehavior} = usePrimaryNavigation();
  const {view} = useCollapsedNavigation({enabled: hoverBehavior === 'activate'});

  const ref = useRef<HTMLUListElement | null>(null);
  const expandTabRef = useRef<HTMLButtonElement | null>(null);

  useNavigationTourModal();

  const {currentStepId} = useNavigationTour();
  // The tour forces the sidebar open regardless of `view`, so this — not
  // `view !== 'expanded'` alone — is the actual collapsed state on screen.
  const isCollapsed = currentStepId === null && view !== 'expanded';
  // Previews replace the collapsed peek, so collapsing hides the sidebar fully.
  const hideCollapsedSidebar = isCollapsed && hoverBehavior === 'preview';
  const canExpandSidebar = hideCollapsedSidebar && hasSecondaryNavigation(activeGroup);
  const {hoverProps, isHovered} = useHover({isDisabled: !canExpandSidebar});
  const [isHeaderFocused, setHeaderFocused] = useState(false);
  const {focusWithinProps} = useFocusWithin({onFocusWithinChange: setHeaderFocused});
  // Expanding unmounts the Expand tab, so focus would otherwise fall to the body.
  const focusSidebarOnExpandRef = useRef(false);
  const focusSidebarOnExpand = useCallback((sidebar: HTMLDivElement | null) => {
    if (sidebar && focusSidebarOnExpandRef.current) {
      focusSidebarOnExpandRef.current = false;
      (getFocusableTreeWalker(sidebar).firstChild() as HTMLElement | null)?.focus();
    }
  }, []);

  useLLMContext({
    contextHint: isSettingsNavigation
      ? "The settings navigation sidebar — a primary icon rail with a 'Back to app' " +
        'button and the Org, Project and Account settings scopes, plus a secondary ' +
        'panel listing the settings pages of the active scope. Child nodes carry ' +
        "the secondary panel's own detail."
      : "The org's left-hand navigation sidebar — a primary icon rail (Issues, " +
        'Explore, Dashboards, Insights, Monitors, ...) ' +
        'plus a secondary panel for whichever group is active. Child nodes carry ' +
        "each active secondary panel's own detail (starred views/queries/dashboards, " +
        'issue counts, settings categories, etc).',
    activeGroup,
    isCollapsed,
  });

  const [secondarySidebarWidth] = useSyncedLocalStorageState(
    NAVIGATION_SIDEBAR_SECONDARY_WIDTH_LOCAL_STORAGE_KEY,
    SECONDARY_SIDEBAR_WIDTH
  );

  const sidebarAnimationProps = useMemo(
    () =>
      makeCollapsedSecondaryWrapperAnimationProps(view === 'peek', secondarySidebarWidth),
    [view, secondarySidebarWidth]
  );

  const secondarySidebar = (
    <SecondaryNavigation.Sidebar ref={focusSidebarOnExpand}>
      <SecondaryNavigationContent group={activeGroup} />
    </SecondaryNavigation.Sidebar>
  );

  return (
    <Fragment>
      <PrimaryNavigation.Sidebar>
        <PrimaryNavigation.SidebarHeader {...hoverProps} {...focusWithinProps}>
          {isSettingsNavigation && organization ? (
            <SettingsNavigationBackButton organizationSlug={organization.slug} />
          ) : organization ? (
            <OrganizationDropdown />
          ) : (
            <UserDropdown />
          )}
          {canExpandSidebar && (isHovered || isHeaderFocused) && (
            <PrimaryNavigation.ExpandTab
              ref={expandTabRef}
              onExpand={() => {
                focusSidebarOnExpandRef.current = true;
              }}
            />
          )}
        </PrimaryNavigation.SidebarHeader>
        <PrimaryNavigation.List ref={ref}>
          {isSettingsNavigation && organization ? (
            <SettingsPrimaryNavigationItems organizationSlug={organization.slug} />
          ) : (
            <PrimaryNavigationItems listRef={ref} expandTabRef={expandTabRef} />
          )}
        </PrimaryNavigation.List>

        {organization && (
          <SizeProvider size="sm">
            <Stack
              gap={layout === 'mobile' ? undefined : 'md'}
              marginTop="auto"
              paddingBottom="md"
            >
              <PrimaryNavigation.FooterItems>
                <PrimaryNavigationCommandPalette />
                <PrimaryNavigationFooterItems>
                  <ErrorBoundary customComponent={null}>
                    <PrimaryNavigationWhatsNew />
                  </ErrorBoundary>
                  <PrimaryNavigationHelpMenu />
                </PrimaryNavigationFooterItems>
              </PrimaryNavigation.FooterItems>
              <PrimaryNavigation.FooterItems>
                <PrimaryNavigationFooterItemsUserDropdown />
              </PrimaryNavigation.FooterItems>
            </Stack>
          </SizeProvider>
        )}
      </PrimaryNavigation.Sidebar>

      {hasSecondaryNavigation(activeGroup) &&
        !hideCollapsedSidebar &&
        (isCollapsed ? (
          <CollapsedSecondaryWrapper
            data-visible={view === 'peek'}
            data-test-id="collapsed-secondary-sidebar"
            height="100%"
            left={`${PRIMARY_SIDEBAR_WIDTH}px`}
            top={0}
            position="absolute"
            background="primary"
            {...sidebarAnimationProps}
          >
            {secondarySidebar}
          </CollapsedSecondaryWrapper>
        ) : (
          secondarySidebar
        ))}
    </Fragment>
  );
}

export const Navigation = registerLLMContext('navigation', NavigationImpl);

export function SettingsNavigationBackButton({
  organizationSlug,
}: {
  organizationSlug: string;
}) {
  const {setActiveGroup, layout} = usePrimaryNavigation();
  const {setView} = useSecondaryNavigation();
  return (
    <LinkButton
      size="sm"
      icon={<IconArrow direction="left" aria-hidden="true" />}
      aria-label={t('Back to app')}
      analyticsEventKey="settings.back_to_app_clicked"
      analyticsEventName="Settings: Back to App Clicked"
      tooltipProps={{title: t('Back to app')}}
      to={getReturnPath(
        getSettingsReturnPathKey(organizationSlug),
        `/organizations/${organizationSlug}/issues/`
      )}
      onClick={() => {
        setActiveGroup(null);
        if (layout === 'mobile') {
          setView('collapsed');
        }
      }}
    />
  );
}

export function SettingsPrimaryNavigationItems({
  organizationSlug,
}: {
  organizationSlug: string;
}) {
  const {projects} = useProjects();
  const {selection} = usePageFilters();
  const {scope: activeScope, projectSlug: activeProjectSlug} = useSettingsScope();
  // Stored by ID, not slug, so renaming the project does not lose it.
  const [lastProjectId, setLastProjectId] = useSessionStorage<string | null>(
    getSettingsLastProjectKey(organizationSlug),
    null
  );
  const activeProjectId = projects.find(({slug}) => slug === activeProjectSlug)?.id;

  useEffect(() => {
    if (activeProjectId && activeProjectId !== lastProjectId) {
      setLastProjectId(activeProjectId);
    }
  }, [activeProjectId, lastProjectId, setLastProjectId]);

  // The remembered project can be deleted or lose access since it was stored.
  const rememberedProject = projects.find(({id}) => id === lastProjectId);
  const filteredProject =
    selection.projects.length === 1
      ? projects.find(({id}) => id === String(selection.projects[0]))
      : undefined;
  const projectSlug =
    activeProjectSlug ??
    (
      rememberedProject ??
      filteredProject ??
      sortProjectsByBookmarkAndMembership(projects)[0]
    )?.slug;
  const projectSettingsPath = `/settings/${organizationSlug}/projects/`;
  const items: Array<{key: SettingsScope; label: string; to: string}> = [
    {key: 'org', label: t('Org'), to: `/settings/${organizationSlug}/`},
    {
      key: 'project',
      label: t('Project'),
      to: projectSlug ? `${projectSettingsPath}${projectSlug}/` : projectSettingsPath,
    },
    {key: 'account', label: t('Account'), to: '/settings/account/'},
  ];

  return items.map(({key, label, to}) => {
    const linkProps = {scope: key, label, to, isActive: key === activeScope};

    // The tour's last step navigates to org settings, so it highlights the Org link.
    return key === 'org' ? (
      <NavigationTourElement
        key={to}
        id={NavigationTour.SETTINGS}
        title={null}
        description={null}
      >
        {tourProps => <SettingsScopeLink {...linkProps} tourProps={tourProps} />}
      </NavigationTourElement>
    ) : (
      <SettingsScopeLink key={to} {...linkProps} />
    );
  });
}

function SettingsScopeLink({
  scope,
  label,
  to,
  isActive,
  tourProps,
}: {
  isActive: boolean;
  label: string;
  scope: SettingsScope;
  to: string;
  tourProps?: Parameters<NavigationTourElementProps['children']>[0];
}) {
  return (
    <PrimaryNavigation.ListItem>
      <PrimaryNavigation.Link
        to={to}
        analyticsKey={`settings-${scope}`}
        label={label}
        aria-current={isActive ? 'location' : undefined}
        {...tourProps}
      >
        {getSettingsScopeIcon(scope)}
      </PrimaryNavigation.Link>
    </PrimaryNavigation.ListItem>
  );
}

function InboxNavigationItem(props: LinkProps & {to: string}) {
  const organization = useOrganization();
  const {savedFilters} = useSavedInboxFilters();
  const {data} = useQuery(inboxUnreadCountApiOptions(organization, savedFilters));

  return (
    <PrimaryNavigation.ListItem>
      <PrimaryNavigation.Link
        analyticsKey="inbox"
        label={t('Inbox')}
        unreadCount={data?.count}
        {...props}
      >
        <IconMail />
      </PrimaryNavigation.Link>
    </PrimaryNavigation.ListItem>
  );
}

interface PrimaryNavigationItemsProps {
  /** Interacting with the Expand tab keeps an open preview open. */
  expandTabRef?: RefObject<HTMLButtonElement | null>;
  listRef?: RefObject<HTMLUListElement | null>;
}

export function PrimaryNavigationItems({
  expandTabRef,
  listRef,
}: PrimaryNavigationItemsProps) {
  const organization = useOrganization({allowNull: true});
  const investigationsEnabled = useInvestigationsEnabled();
  const automationsEnabled = useAutomationsEnabled();
  const classifiersEnabled = useClassifiersEnabled();

  const fallbackRef = useRef<HTMLUListElement>(null);

  const makeActivateProps = useActivateNavigationGroupOnHover({
    ref: listRef ?? fallbackRef,
  });

  const {hoverBehavior} = usePrimaryNavigation();
  const {currentStepId} = useNavigationTour();
  const {makePreviewProps, previewCard} = usePrimaryNavigationPreview({
    enabled: hoverBehavior === 'preview' && currentStepId === null,
    ignoreInteractOutsideRef: expandTabRef,
  });

  const makeNavigationItemProps =
    hoverBehavior === 'preview' ? makePreviewProps : makeActivateProps;

  if (!organization) {
    return (
      <PrimaryNavigation.ListItem>
        <PrimaryNavigation.Link
          to="/settings/account/"
          analyticsKey="settings"
          label={t('Settings')}
          {...makeNavigationItemProps('settings', '/settings/account/', '/settings/')}
        >
          <IconSettings />
        </PrimaryNavigation.Link>
      </PrimaryNavigation.ListItem>
    );
  }

  const seerPath = automationsEnabled
    ? getAutomationsPath(organization.slug)
    : investigationsEnabled
      ? getInvestigationsPath(organization.slug)
      : getClassifiersPath(organization.slug);

  const prefix = `organizations/${organization.slug}`;

  return (
    <Fragment>
      {organization.features.includes('universal-inbox') && (
        <InboxNavigationItem
          to={`/${prefix}/inbox/`}
          {...makeNavigationItemProps('inbox', `/${prefix}/inbox/`)}
        />
      )}
      <NavigationTourElement id={NavigationTour.ISSUES} title={null} description={null}>
        {tourProps => (
          <PrimaryNavigation.ListItem>
            <PrimaryNavigation.Link
              to={`/${prefix}/issues/`}
              analyticsKey="issues"
              label={t('Issues')}
              {...mergeProps(
                makeNavigationItemProps('issues', `/${prefix}/issues/`),
                tourProps
              )}
            >
              <IconIssues />
            </PrimaryNavigation.Link>
          </PrimaryNavigation.ListItem>
        )}
      </NavigationTourElement>

      {organization.features.includes('seer-primary-nav') &&
        (investigationsEnabled || automationsEnabled || classifiersEnabled) && (
          <PrimaryNavigation.ListItem>
            <PrimaryNavigation.Link
              to={seerPath}
              analyticsKey="seer"
              label={t('Seer')}
              {...makeNavigationItemProps('seer', seerPath, `/${prefix}/seer`)}
            >
              <IconSeer />
            </PrimaryNavigation.Link>
          </PrimaryNavigation.ListItem>
        )}

      <NavigationTourElement id={NavigationTour.EXPLORE} title={null} description={null}>
        {tourProps => (
          <PrimaryNavigation.ListItem>
            <PrimaryNavigation.Link
              to={`/${prefix}/explore/${getDefaultExploreRoute(organization)}/`}
              analyticsKey="explore"
              label={t('Explore')}
              {...mergeProps(
                makeNavigationItemProps(
                  'explore',
                  `/${prefix}/explore/${getDefaultExploreRoute(organization)}/`,
                  [`/${prefix}/explore`]
                ),
                tourProps
              )}
            >
              <IconCompass />
            </PrimaryNavigation.Link>
          </PrimaryNavigation.ListItem>
        )}
      </NavigationTourElement>

      <NavigationTourElement
        id={NavigationTour.DASHBOARDS}
        title={null}
        description={null}
      >
        {tourProps => (
          <PrimaryNavigation.ListItem>
            <PrimaryNavigation.Link
              to={`/${prefix}/dashboards/`}
              analyticsKey="dashboards"
              label={t('Dashboards')}
              {...mergeProps(
                makeNavigationItemProps(
                  'dashboards',
                  `/${prefix}/dashboards/`,
                  `/${prefix}/dashboard`
                ),
                tourProps
              )}
            >
              <IconDashboard />
            </PrimaryNavigation.Link>
          </PrimaryNavigation.ListItem>
        )}
      </NavigationTourElement>

      {!organization.features.includes('insights-to-dashboards-ui-rollout') && (
        <NavigationTourElement
          id={NavigationTour.INSIGHTS}
          title={null}
          description={null}
        >
          {tourProps => (
            <PrimaryNavigation.ListItem>
              <PrimaryNavigation.Link
                to={`/${prefix}/insights/`}
                analyticsKey="insights"
                label={t('Insights')}
                {...mergeProps(
                  makeNavigationItemProps(
                    'insights',
                    `/${prefix}/insights/`,
                    `/${prefix}/insights`
                  ),
                  tourProps
                )}
              >
                <IconGraph type="area" />
              </PrimaryNavigation.Link>
            </PrimaryNavigation.ListItem>
          )}
        </NavigationTourElement>
      )}

      <PrimaryNavigation.ListItem>
        <PrimaryNavigation.Link
          to={`/${prefix}/monitors/`}
          analyticsKey="monitors"
          label={t('Monitors')}
          {...makeNavigationItemProps('monitors', `/${prefix}/monitors/`)}
        >
          <IconSiren />
        </PrimaryNavigation.Link>
      </PrimaryNavigation.ListItem>

      {previewCard}
    </Fragment>
  );
}

/**
 * Returns the list of items from the footer of the primary navigation
 */
export function PrimaryNavigationFooterItems({children}: PropsWithChildren) {
  const organization = useOrganization({allowNull: true});

  if (!organization) {
    return children;
  }

  return (
    <Fragment>
      <ErrorBoundary customComponent={null}>
        <PrimaryNavigationOnboarding />
      </ErrorBoundary>
      <ErrorBoundary customComponent={null}>
        <Override name="sidebar:try-business" organization={organization} />
      </ErrorBoundary>
      <ErrorBoundary customComponent={null}>
        <Override name="sidebar:seer-config-reminder" organization={organization} />
      </ErrorBoundary>
      <ErrorBoundary customComponent={null}>
        <Override name="sidebar:billing-status" organization={organization} />
      </ErrorBoundary>
      <ErrorBoundary customComponent={null}>
        <PrimaryNavigationServiceIncidents />
      </ErrorBoundary>
      {children}
    </Fragment>
  );
}

/**
 * Returns the user dropdown from the footer of the primary navigation
 */
export function PrimaryNavigationFooterItemsUserDropdown() {
  return <UserDropdown />;
}

const CollapsedSecondaryWrapper = motion.create(Flex);
const makeCollapsedSecondaryWrapperAnimationProps = (
  open: boolean,
  left: number
): MotionProps => {
  return {
    initial: 'hidden',
    animate: open ? 'visible' : 'hidden',
    variants: {visible: {x: 0}, hidden: {x: -left - 10}},
    transition: {
      type: 'spring',
      damping: 50,
      stiffness: 700,
      bounce: 0,
      visualDuration: 0.1,
    },
  };
};
