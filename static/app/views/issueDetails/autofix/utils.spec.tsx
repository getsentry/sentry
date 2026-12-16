import {OrganizationFixture} from 'sentry-fixture/organization';

import * as qs from 'sentry/utils/url/qs';

import {makeSeerLocation, makeSeerQuery} from './utils';

function readSeerDestination(options: Parameters<typeof makeSeerLocation>[0]) {
  const {pathname, search} = makeSeerLocation(options);
  return {pathname, query: qs.parse(search)};
}

describe('makeSeerLocation', () => {
  const withPage = OrganizationFixture({features: ['autofix-page']});
  const withoutPage = OrganizationFixture({features: []});

  it('points at the issue details drawer without the feature', () => {
    const {pathname, search} = makeSeerLocation({
      organization: withoutPage,
      groupId: '101',
    });
    expect(pathname).toBe('/organizations/org-slug/issues/101/');
    expect(search).toMatch(/^\?[^?]/);
    expect(qs.parse(search)).toEqual({seerDrawer: 'true'});
  });

  it('points at the standalone page with the feature', () => {
    const {pathname, search} = makeSeerLocation({organization: withPage, groupId: '101'});
    expect(pathname).toBe('/organizations/org-slug/issues/101/autofix/');
    expect(search).toBe('');
  });

  it('carries an action through to either destination', () => {
    expect(
      readSeerDestination({
        organization: withoutPage,
        groupId: '101',
        action: 'retry_code_changes',
      }).query
    ).toEqual({seerDrawer: 'true', seerDrawerAction: 'retry_code_changes'});

    expect(
      readSeerDestination({
        organization: withPage,
        groupId: '101',
        action: 'retry_code_changes',
      }).query
    ).toEqual({seerDrawerAction: 'retry_code_changes'});
  });

  it('preserves caller query params alongside the seer params', () => {
    expect(
      readSeerDestination({
        organization: withoutPage,
        groupId: '101',
        query: {project: '1', referrer: 'inbox', extra: ['z', null, '', 'a b']},
      }).query
    ).toEqual({
      project: '1',
      referrer: 'inbox',
      extra: ['z', null, '', 'a b'],
      seerDrawer: 'true',
    });
  });

  it('keeps page filters when forwarding a legacy drawer url to the tab', () => {
    expect(
      readSeerDestination({
        organization: withPage,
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
      readSeerDestination({
        organization: withPage,
        groupId: '101',
        action: 'retry_code_changes',
        query: {seerDrawerAction: 'something_else'},
      }).query
    ).toEqual({seerDrawerAction: 'retry_code_changes'});
  });
});

describe('makeSeerQuery', () => {
  const withPage = OrganizationFixture({features: ['autofix-page']});

  it('omits the action param when no action is given', () => {
    expect(makeSeerQuery(withPage)).not.toHaveProperty('seerDrawerAction');
  });
});
