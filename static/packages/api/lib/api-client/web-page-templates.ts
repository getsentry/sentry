/**
 * Paths of Sentry's web pages, by name, with the organization in the path.
 * static/app/router/apiWebPages.spec.tsx checks that each one is a page of the
 * frontend. This file has no imports, so that the frontend's test can load it
 * without building the package.
 */
export const SENTRY_WEB_PAGES = {
  dashboard: "/organizations/{organization_slug}/dashboard/{dashboard_id}/",
  dashboards: "/organizations/{organization_slug}/dashboards/",
  issue: "/organizations/{organization_slug}/issues/{issue_id}/",
  issueEvent: "/organizations/{organization_slug}/issues/{issue_id}/events/{event_id}/",
  issues: "/organizations/{organization_slug}/issues/",
  logs: "/organizations/{organization_slug}/explore/logs/",
  projectSettings: "/settings/{organization_slug}/projects/{project_slug}/",
  release: "/organizations/{organization_slug}/explore/releases/{version}/",
  replay: "/organizations/{organization_slug}/explore/replays/{replay_id}/",
  trace: "/organizations/{organization_slug}/explore/traces/trace/{trace_id}/",
} as const;
