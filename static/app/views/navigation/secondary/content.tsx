import {lazy, Suspense, type ReactNode} from 'react';

import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {unreachable} from 'sentry/utils/unreachable';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {NavigationGroup} from 'sentry/views/navigation/primaryNavigationContext';

import {IssuesSecondaryNavigation} from './sections/issues/issuesSecondaryNavigation';
import {SeerSecondaryNavigation} from './sections/seer/seerSecondaryNavigation';

const AdminSecondaryNavigation = lazy(() =>
  import('./sections/admin/adminSecondaryNavigation').then(m => ({
    default: m.AdminSecondaryNavigation,
  }))
);
const DashboardsSecondaryNavigation = lazy(() =>
  import('./sections/dashboards/dashboardsSecondaryNavigation').then(m => ({
    default: m.DashboardsSecondaryNavigation,
  }))
);
const ExploreSecondaryNavigation = lazy(() =>
  import('./sections/explore/exploreSecondaryNavigation').then(m => ({
    default: m.ExploreSecondaryNavigation,
  }))
);
const InsightsSecondaryNavigation = lazy(() =>
  import('./sections/insights/insightsSecondaryNavigation').then(m => ({
    default: m.InsightsSecondaryNavigation,
  }))
);
const MonitorsSecondaryNavigation = lazy(() =>
  import('./sections/monitors/monitorsSecondaryNavigation').then(m => ({
    default: m.MonitorsSecondaryNavigation,
  }))
);
const ProjectsSecondaryNavigation = lazy(() =>
  import('./sections/projects/projectsSecondaryNavigation').then(m => ({
    default: m.ProjectsSecondaryNavigation,
  }))
);
const SettingsSecondaryNavigation = lazy(() =>
  import('./sections/settings/settingsSecondaryNavigation').then(m => ({
    default: m.SettingsSecondaryNavigation,
  }))
);

export function SecondaryNavigationContent({group}: {group: NavigationGroup}): ReactNode {
  // The boundaries are keyed by group so that a section still loading shows
  // an empty panel at once. An unkeyed Suspense that is already showing a
  // section would instead hold the whole route transition until the next
  // section's chunk arrives. The error boundary keeps a failed chunk from
  // taking the page down with it.
  return (
    <ErrorBoundary mini resetKey={group}>
      <Suspense key={group} fallback={null}>
        <SecondaryNavigationSection group={group} />
      </Suspense>
    </ErrorBoundary>
  );
}

function SecondaryNavigationSection({group}: {group: NavigationGroup}): ReactNode {
  const organization = useOrganization({allowNull: true});

  switch (group) {
    // Groups without a secondary navigation must also set
    // `secondaryNavigation: false` in `PRIMARY_NAVIGATION_GROUP_CONFIG`.
    case 'inbox':
    case 'prevent':
      return null;
    case 'issues':
      return <IssuesSecondaryNavigation />;
    case 'insights':
      if (organization?.features.includes('insights-to-dashboards-ui-rollout')) {
        return <DashboardsSecondaryNavigation />;
      }
      return <InsightsSecondaryNavigation />;
    case 'dashboards':
      return <DashboardsSecondaryNavigation />;
    case 'explore':
      return <ExploreSecondaryNavigation />;
    case 'seer':
      return <SeerSecondaryNavigation />;
    case 'projects':
      return <ProjectsSecondaryNavigation />;
    case 'monitors':
      return <MonitorsSecondaryNavigation />;
    case 'settings':
      return <SettingsSecondaryNavigation />;
    case 'admin':
      return <AdminSecondaryNavigation />;
    default:
      unreachable(group);
      return null;
  }
}
