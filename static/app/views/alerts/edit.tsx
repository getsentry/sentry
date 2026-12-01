import {useState} from 'react';

import {Stack} from '@sentry/scraps/layout';

import * as Layout from 'sentry/components/layouts/thirds';
import {SentryDocumentTitle} from 'sentry/components/sentryDocumentTitle';
import {useRouteAnalyticsEventNames} from 'sentry/utils/routeAnalytics/useRouteAnalyticsEventNames';
import {useRouteAnalyticsParams} from 'sentry/utils/routeAnalytics/useRouteAnalyticsParams';
import {useLocation} from 'sentry/utils/useLocation';
import {useOrganization} from 'sentry/utils/useOrganization';
import {useParams} from 'sentry/utils/useParams';
import {UptimeRulesEdit} from 'sentry/views/detectors/components/uptime/edit';

import {BuilderBreadCrumbs} from './builder/builderBreadCrumbs';
import {useAlertBuilderOutlet} from './builder/projectProvider';
import {CronRulesEdit} from './rules/crons/edit';
import {CombinedAlertType} from './types';

type RouteParams = {projectId: string; ruleId: string};

export default function ProjectAlertsEditor() {
  const organization = useOrganization();
  const location = useLocation();
  const params = useParams<RouteParams>();
  const {project} = useAlertBuilderOutlet();

  const [title, setTitle] = useState('');

  const alertTypeUrls = [
    {url: '/alerts/uptime-rules/', type: CombinedAlertType.UPTIME},
    {url: '/alerts/crons-rules/', type: CombinedAlertType.CRONS},
  ] as const;

  const alertType = alertTypeUrls.find(({url}) => location.pathname.includes(url))?.type;

  useRouteAnalyticsEventNames('edit_alert_rule.viewed', 'Edit Alert Rule: Viewed');
  useRouteAnalyticsParams({organization, project_id: project.id, alert_type: alertType});

  return (
    <Stack flex={1}>
      <SentryDocumentTitle
        title={title}
        orgSlug={organization.slug}
        projectSlug={project.slug}
      />
      <BuilderBreadCrumbs organization={organization} title={title} />
      <Layout.Body>
        {alertType === CombinedAlertType.UPTIME && (
          <UptimeRulesEdit
            params={params}
            organization={organization}
            onChangeTitle={setTitle}
          />
        )}
        {alertType === CombinedAlertType.CRONS && (
          <CronRulesEdit
            organization={organization}
            project={project}
            onChangeTitle={setTitle}
          />
        )}
      </Layout.Body>
    </Stack>
  );
}
