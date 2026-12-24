import type {LocationDescriptor} from 'history';

import {hasEveryAccess} from 'sentry/components/acl/access';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {isDemoModeActive} from 'sentry/utils/demoMode';
import type {EventView} from 'sentry/utils/discover/eventView';
import {decodeScalar} from 'sentry/utils/queryString';
import {getMetricMonitorUrl} from 'sentry/views/insights/common/utils/getMetricMonitorUrl';

import {
  AlertWizardRuleTemplates,
  DEFAULT_WIZARD_TEMPLATE,
  type MetricAlertType,
} from './wizard/options';

/**
 * Builds the metric monitor creation URL for a Discover event view.
 */
export function getCreateAlertFromViewUrl({
  projects,
  eventView,
  organization,
  referrer,
  alertType,
}: {
  eventView: EventView;
  organization: Organization;
  projects: Project[];
  alertType?: MetricAlertType;
  referrer?: string;
}): LocationDescriptor {
  const project = projects.find(p => p.id === `${eventView.project[0]}`);
  const queryParams = eventView.generateQueryStringObject();

  let query = decodeScalar(queryParams.query);
  if (project && query?.includes(`project:${project.slug}`)) {
    query = query.replace(`project:${project.slug}`, '');
  }

  const alertTemplate = alertType
    ? AlertWizardRuleTemplates[alertType]
    : DEFAULT_WIZARD_TEMPLATE;

  return getMetricMonitorUrl({
    project,
    environment: queryParams.environment,
    aggregate: decodeScalar(queryParams.yAxis) ?? alertTemplate.aggregate,
    dataset: alertTemplate.dataset,
    organization,
    query,
    referrer,
    eventTypes: [alertTemplate.eventTypes],
  });
}

export function canCreateAlerts(organization: Organization, projects: Project[]) {
  return (
    isDemoModeActive() ||
    hasEveryAccess(['alerts:write'], {organization}) ||
    projects.some(p => hasEveryAccess(['alerts:write'], {project: p}))
  );
}
