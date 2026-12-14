import {useEffect, useRef, useState} from 'react';
import {useTheme} from '@emotion/react';
import {mergeProps, mergeRefs} from '@react-aria/utils';
import {IconAdd} from '@sentry/icons/add';
import {IconBuilding} from '@sentry/icons/building';
import {IconCreditCard} from '@sentry/icons/creditCard';
import {IconSettings} from '@sentry/icons/settings';
import partition from 'lodash/partition';

import {getOrganizationAvatarProps, ProjectAvatar} from '@sentry/scraps/avatar';
import {AvatarButton} from '@sentry/scraps/avatarButton';
import {
  DropdownMenu,
  type DropdownMenuProps,
  type MenuItemProps,
} from '@sentry/scraps/dropdownMenu';
import type {MenuItemTrailingAction} from '@sentry/scraps/menu';
import {useSizeContext} from '@sentry/scraps/sizeContext';

import {BookmarkStarIcon} from 'sentry/components/projects/bookmarkStar';
import {useUpdateProjectBookmark} from 'sentry/components/projects/useUpdateProjectBookmark';
import {t} from 'sentry/locale';
import {getOverride} from 'sentry/overrideRegistry';
import type {Organization, OrganizationSummary} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {omit} from 'sentry/utils/object/omit';
import {getOrganizationItemProps} from 'sentry/utils/organization/getOrganizationItemProps';
import {
  type CreateOrganizationLink,
  useCreateOrganizationLink,
} from 'sentry/utils/organization/useCreateOrganizationLink';
import {useOrganizationSwitcher} from 'sentry/utils/organization/useOrganizationSwitcher';
import {groupProjectsByMembership} from 'sentry/utils/project/groupProjectsByMembership';
import {sortProjectsByBookmarkAndMembership} from 'sentry/utils/project/sortProjects';
import {replaceRouterParams} from 'sentry/utils/replaceRouterParams';
import {resolveRoute} from 'sentry/utils/resolveRoute';
import {makeProjectsPathname} from 'sentry/utils/url/projectPathnames';
import {useCanCreateProject} from 'sentry/utils/useCanCreateProject';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useOrganizations} from 'sentry/utils/useOrganizations';
import {useProjects} from 'sentry/utils/useProjects';
import {
  SettingsNavigationTourElement,
  useSettingsNavigationTour,
} from 'sentry/views/navigation/settingsNavigationTour';
import {isItemVisible} from 'sentry/views/settings/components/settingsNavigationGroup';
import {getSettingsScopeTitle} from 'sentry/views/settings/settingsScope';

import {NavigationMenuHeader} from './navigationMenuHeader';

const QUICK_ACCESS_PROJECT_LIMIT = 5;

export const ORGANIZATION_MENU_MAX_WIDTH = 258;

type OrgMenuProjectSource = 'quick_access' | 'all_projects';

interface OrganizationDropdownProps {
  /**
   * When true, hides the links into the current organization: settings and
   * project settings.
   */
  hideCurrentOrganizationLinks?: boolean;
}

export function OrganizationDropdown(props: OrganizationDropdownProps) {
  const organizations = useOrganizations();
  const {canSwitch} = useOrganizationSwitcher();
  const createOrganizationLink = useCreateOrganizationLink();
  const theme = useTheme();
  const portalContainerRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    portalContainerRef.current = document.body;
  }, []);

  const organization = useOrganization();
  const useBillingNavConfig =
    getOverride('react-hook:use-billing-navigation-config') ?? (() => null);
  const billingNavConfig = useBillingNavConfig(); // oxlint-disable-line react/hooks -- Hook comes from the override registry, which is populated before React renders.
  // Reuses the settings nav item, so the menu shows Subscription to the same
  // users as the settings nav does.
  const subscriptionNavItem = billingNavConfig?.items.find(
    item => item.id === 'subscription'
  );
  const canViewSubscription =
    !!billingNavConfig &&
    !!subscriptionNavItem &&
    isItemVisible(subscriptionNavItem, {
      ...billingNavConfig,
      access: new Set(organization.access),
      features: new Set(organization.features),
      organization,
    });
  const settingsTour = useSettingsNavigationTour();
  const [isMenuOpen, setMenuOpen] = useState(false);
  const isProjectTourActive = settingsTour?.currentStepId === 'projects';

  const [activeOrgs, inactiveOrgs] = partition(
    organizations.filter(org => org.slug !== organization.slug),
    org => org.status.id === 'active'
  );

  const {projects, initiallyLoaded} = useProjects();
  const hasNoProjects = initiallyLoaded && projects.length === 0;
  const canCreateProject = useCanCreateProject();

  // Bookmark state for in-flight toggles, keyed by project ID. Cleared once the
  // request settles: on success ProjectsStore has the new value, on error the
  // project falls back to its previous state.
  const [pendingBookmarks, setPendingBookmarks] = useState<Record<string, boolean>>({});
  // Captured when the menu opens, so toggling a bookmark does not reorder the
  // open menu.
  const [bookmarkedSnapshot, setBookmarkedSnapshot] = useState<Set<string>>();
  const {mutate: toggleBookmark} = useUpdateProjectBookmark({
    organization,
    onMutate: ({project, isBookmarked}) => {
      setPendingBookmarks(prev => ({...prev, [project.id]: isBookmarked}));
    },
    onSettled: ({project}) => {
      setPendingBookmarks(prev => omit(prev, [project.id]));
    },
  });

  const makeBookmarkAction = (
    project: Project,
    source: OrgMenuProjectSource
  ): MenuItemTrailingAction => {
    const isBookmarked = pendingBookmarks[project.id] ?? project.isBookmarked;
    return {
      icon: <BookmarkStarIcon isBookmarked={isBookmarked} />,
      label: isBookmarked ? t('Remove Bookmark') : t('Bookmark'),
      busy: project.id in pendingBookmarks,
      onAction: () => {
        trackAnalytics('settings.org_menu.project_bookmark_toggled', {
          organization,
          bookmarked: !isBookmarked,
          source,
        });
        toggleBookmark({project, isBookmarked: !isBookmarked});
      },
    };
  };

  const makeSettingsProjectMenuItem = (
    project: Project,
    source: OrgMenuProjectSource
  ): MenuItemProps => ({
    ...makeProjectMenuItem(
      project,
      organization,
      makeBookmarkAction(project, source),
      source === 'quick_access' ? 'quick-access-project' : 'project'
    ),
    onAction: () =>
      trackAnalytics('settings.org_menu.project_clicked', {organization, source}),
  });

  const avatarProps = getOrganizationAvatarProps(organization);

  const size = useSizeContext();

  const trigger: DropdownMenuProps['trigger'] = triggerProps => (
    <SettingsNavigationTourElement
      id="entry"
      position="bottom-start"
      title={t('Access Settings here')}
      description={t(
        'Consider this a breaking change to your muscle memory. Worth the upgrade, we swear.'
      )}
    >
      {tourProps => (
        <AvatarButton
          avatar={avatarProps}
          size={size}
          aria-label={t('Toggle organization menu')}
          {...mergeProps(triggerProps, {className: tourProps.className})}
          ref={mergeRefs(triggerProps.ref, tourProps.ref)}
        />
      )}
    </SettingsNavigationTourElement>
  );
  const createOrganizationItem =
    createOrganizationLink && makeCreateOrganizationMenuItem(createOrganizationLink);

  // Unbookmarked projects fill the remaining slots, so the list is not empty
  // when nothing is bookmarked.
  const quickAccessProjects = sortProjectsByBookmarkAndMembership(
    projects,
    bookmarkedSnapshot
  ).slice(0, QUICK_ACCESS_PROJECT_LIMIT);

  return (
    <SettingsNavigationTourElement
      id="projects"
      position="right"
      title={
        hasNoProjects
          ? getSettingsScopeTitle('project')
          : t('Quick settings-access for your important Projects')
      }
      description={
        hasNoProjects
          ? canCreateProject
            ? t(
                'Create your first project from this menu. Then star projects to pin their settings shortcuts to this list.'
              )
            : t(
                'Project settings shortcuts will appear here when projects are available to you. Star projects to pin them to this list.'
              )
          : t(
              'Pin your important Projects to this list, by starring them in the Project page filter.'
            )
      }
    >
      {projectsTourProps => (
        <DropdownMenu
          isOpen={isProjectTourActive || isMenuOpen}
          onOpenChange={open => {
            setMenuOpen(open);
            if (open) {
              setBookmarkedSnapshot(
                new Set(
                  projects
                    .filter(project => project.isBookmarked)
                    .map(project => project.id)
                )
              );
            }
            if (!open && isProjectTourActive) {
              settingsTour?.endTour();
            }
          }}
          // Keep the menu open while the tour points into it.
          isDismissable={!isProjectTourActive}
          shouldCloseOnBlur={!isProjectTourActive}
          usePortal
          portalContainerRef={portalContainerRef}
          zIndex={theme.zIndex.modal}
          trigger={trigger}
          maxWidth={ORGANIZATION_MENU_MAX_WIDTH}
          menuTitle={
            <NavigationMenuHeader
              organization={organization}
              projectCount={projects.length}
            />
          }
          items={[
            {
              key: 'organization',
              textValue: organization.name,
              children: [
                {
                  key: 'settings',
                  label: t('Settings'),
                  leadingItems: <IconSettings />,
                  to: `/settings/${organization.slug}/`,
                  onAction: () =>
                    trackAnalytics('settings.entry_point_clicked', {
                      organization,
                      entry_point: 'org_menu',
                    }),
                  hidden:
                    props.hideCurrentOrganizationLinks ||
                    !organization.access?.includes('org:read'),
                },
                {
                  key: 'subscription',
                  label: subscriptionNavItem?.title,
                  leadingItems: <IconCreditCard />,
                  to: subscriptionNavItem
                    ? replaceRouterParams(subscriptionNavItem.path, {
                        orgId: organization.slug,
                      })
                    : undefined,
                  onAction: () =>
                    trackAnalytics('settings.entry_point_clicked', {
                      organization,
                      entry_point: 'org_menu_subscription',
                    }),
                  hidden: props.hideCurrentOrganizationLinks || !canViewSubscription,
                },
                {
                  key: 'switch-organization',
                  label: t('Switch'),
                  leadingItems: <IconBuilding />,
                  submenu: true,
                  hidden: !canSwitch,
                  children: [
                    {
                      key: 'active-orgs',
                      children: activeOrgs
                        .toSorted((a, b) =>
                          a.name < b.name ? -1 : a.name > b.name ? 1 : 0
                        )
                        .map(makeOrganizationMenuItem),
                      hidden: activeOrgs.length === 0,
                    },
                    {
                      key: 'inactive-orgs',
                      children: inactiveOrgs
                        .toSorted((a, b) =>
                          a.name < b.name ? -1 : a.name > b.name ? 1 : 0
                        )
                        .map(makeOrganizationMenuItem),
                      hidden: inactiveOrgs.length === 0,
                    },
                  ],
                },
                ...(createOrganizationItem ? [createOrganizationItem] : []),
              ],
            },
            {
              key: 'project-settings',
              label: getSettingsScopeTitle('project'),
              ref: projectsTourProps.ref,
              hidden: props.hideCurrentOrganizationLinks,
              children: [
                ...quickAccessProjects.map(project =>
                  makeSettingsProjectMenuItem(project, 'quick_access')
                ),
                {
                  key: 'view-all-projects',
                  label: t('View All Projects'),
                  leadingItems: <span aria-hidden="true" />,
                  submenu: {
                    title: t('All Projects'),
                    emptyMessage: t('No projects found'),
                    search: {placeholder: t('Search')},
                    maxWidth: ORGANIZATION_MENU_MAX_WIDTH,
                  },
                  hidden: projects.length === 0,
                  children: groupProjectsByMembership(projects, bookmarkedSnapshot).map(
                    group => ({
                      key: group.key,
                      label: group.label,
                      children: group.projects.map(project =>
                        makeSettingsProjectMenuItem(project, 'all_projects')
                      ),
                    })
                  ),
                },
                {
                  key: 'create-project',
                  label: t('Create Project'),
                  leadingItems: <IconAdd />,
                  to: canCreateProject
                    ? makeProjectsPathname({path: '/new/', organization})
                    : undefined,
                  disabled: !canCreateProject,
                },
              ],
            },
          ]}
        />
      )}
    </SettingsNavigationTourElement>
  );
}

function makeProjectMenuItem(
  project: Project,
  organization: Organization,
  trailingAction: MenuItemTrailingAction,
  keyPrefix = 'project'
): MenuItemProps {
  return {
    key: `${keyPrefix}-${project.id}`,
    label: project.slug,
    leadingItems: <ProjectAvatar project={project} size={16} />,
    trailingAction,
    to: `/settings/${organization.slug}/projects/${project.slug}/`,
  };
}

function makeOrganizationMenuItem(org: OrganizationSummary): MenuItemProps {
  return {
    key: org.id,
    ...getOrganizationItemProps(org),
    to: resolveRoute(`/organizations/${org.slug}/issues/`, null, org),
  };
}

function makeCreateOrganizationMenuItem(link: CreateOrganizationLink): MenuItemProps {
  return {
    key: 'create-organization',
    leadingItems: <IconAdd />,
    label: t('Create Organization'),
    ...('href' in link ? {externalHref: link.href} : {to: link.to}),
  };
}
