import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, waitFor, type RouterConfig} from 'sentry-test/reactTestingLibrary';

import {
  makeMonitorBasePathname,
  makeMonitorDetailsPathname,
} from 'sentry/views/detectors/pathnames';

import MetricAlertRuleDetailsRedirect from './metricAlertRuleDetails';

describe('MetricAlertRuleDetailsRedirect', () => {
  const organization = OrganizationFixture({slug: 'org-slug'});
  const route = '/organizations/:orgId/alerts/rules/details/:ruleId/';
  const pathname = `/organizations/${organization.slug}/alerts/rules/details/1/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('redirects to issue details when a notification link has an open period', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/incident-groupopenperiod/`,
      body: {
        groupId: 'group-1',
        incidentId: null,
        incidentIdentifier: 'alert-1',
        openPeriodId: 'open-1',
      },
      match: [MockApiClient.matchQuery({incident_identifier: 'alert-1'})],
    });
    const detectorRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/alert-rule-detector/`,
      body: {alertRuleId: '1', detectorId: 'detector-1', ruleId: null},
    });

    const initialRouterConfig: RouterConfig = {
      route,
      location: {
        pathname,
        query: {alert: 'alert-1', notification_uuid: 'notification-uuid'},
      },
    };

    const {router} = render(<MetricAlertRuleDetailsRedirect />, {
      organization,
      initialRouterConfig,
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/issues/group-1/`
      );
    });
    expect(router.location.query).toMatchObject({openPeriod: 'open-1'});
    expect(detectorRequest).not.toHaveBeenCalled();
  });

  it('redirects to the monitors list when a notification link has no open period', async () => {
    const openPeriodRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/incident-groupopenperiod/`,
      statusCode: 404,
      body: {},
    });

    const initialRouterConfig: RouterConfig = {
      route,
      location: {
        pathname,
        query: {alert: 'alert-404', notification_uuid: 'notification-uuid'},
      },
    };

    const {router} = render(<MetricAlertRuleDetailsRedirect />, {
      organization,
      initialRouterConfig,
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(makeMonitorBasePathname(organization.slug));
    });
    expect(openPeriodRequest).toHaveBeenCalledTimes(1);
  });

  it('redirects to the monitor details when the rule has a detector', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/alert-rule-detector/`,
      body: {alertRuleId: '1', detectorId: 'detector-1', ruleId: null},
      match: [MockApiClient.matchQuery({alert_rule_id: '1'})],
    });

    const {router} = render(<MetricAlertRuleDetailsRedirect />, {
      organization,
      initialRouterConfig: {route, location: {pathname}},
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(
        makeMonitorDetailsPathname(organization.slug, 'detector-1')
      );
    });
  });

  it('redirects to the monitors list when the rule has no detector', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/alert-rule-detector/`,
      statusCode: 404,
      body: {},
    });

    const {router} = render(<MetricAlertRuleDetailsRedirect />, {
      organization,
      initialRouterConfig: {route, location: {pathname}},
    });

    await waitFor(() => {
      expect(router.location.pathname).toBe(makeMonitorBasePathname(organization.slug));
    });
  });
});
