import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {EventView} from 'sentry/utils/discover/eventView';
import {DEFAULT_EVENT_VIEW} from 'sentry/views/discover/results/data';

import {canCreateAlerts, getCreateAlertFromViewUrl} from './createAlertFromView';

describe('getCreateAlertFromViewUrl', () => {
  it('builds the monitor url and removes a duplicate project filter', () => {
    const organization = OrganizationFixture();
    const projects = [ProjectFixture()];
    const eventView = EventView.fromSavedQuery({
      ...DEFAULT_EVENT_VIEW,
      query: 'event.type:error project:project-slug',
      projects: [2],
    });

    expect(getCreateAlertFromViewUrl({organization, projects, eventView})).toEqual(
      expect.objectContaining({
        pathname: '/organizations/org-slug/monitors/new/settings',
        query: expect.objectContaining({
          detectorType: 'metric_issue',
          dataset: 'errors',
          aggregate: 'count()',
          query: 'event.type:error ',
          project: '2',
        }),
      })
    );
  });
});

describe('canCreateAlerts', () => {
  it('requires alerts:write on the organization or a project', () => {
    const projects = [{...ProjectFixture(), access: []}];

    expect(canCreateAlerts(OrganizationFixture({access: []}), projects)).toBe(false);
    expect(
      canCreateAlerts(OrganizationFixture({access: ['alerts:write']}), projects)
    ).toBe(true);
  });
});
