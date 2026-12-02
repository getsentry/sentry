import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeSeerLocation} from './utils';

describe('makeSeerLocation', () => {
  const organization = OrganizationFixture();

  it('points at the autofix tab', () => {
    expect(makeSeerLocation({organization, groupId: '101'})).toEqual({
      pathname: '/organizations/org-slug/issues/101/autofix/',
      query: {},
    });
  });

  it('carries an action through', () => {
    expect(
      makeSeerLocation({organization, groupId: '101', action: 'retry_code_changes'}).query
    ).toEqual({seerDrawerAction: 'retry_code_changes'});
  });

  it('omits the action param when no action is given', () => {
    expect(makeSeerLocation({organization, groupId: '101'}).query).not.toHaveProperty(
      'seerDrawerAction'
    );
  });

  it('keeps page filters when forwarding a legacy drawer url to the tab', () => {
    expect(
      makeSeerLocation({
        organization,
        groupId: '101',
        query: {project: '1', environment: 'prod', statsPeriod: '7d', seerDrawer: 'true'},
      })
    ).toEqual({
      pathname: '/organizations/org-slug/issues/101/autofix/',
      query: {project: '1', environment: 'prod', statsPeriod: '7d'},
    });
  });

  it('lets the action argument win over a stale one in the caller query', () => {
    expect(
      makeSeerLocation({
        organization,
        groupId: '101',
        action: 'retry_code_changes',
        query: {seerDrawerAction: 'something_else'},
      }).query
    ).toEqual({seerDrawerAction: 'retry_code_changes'});
  });
});
