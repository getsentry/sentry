import {isValidElement} from 'react';

import {initializeOrg} from 'sentry-test/initializeOrg';

import {openModal} from '@sentry/scraps/modal/store';

import {ConfigStore} from 'sentry/stores/configStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {Config} from 'sentry/types/system';

import {navigateTo} from './navigation';

jest.mock('@sentry/scraps/modal/store');

describe('navigation ActionCreator', () => {
  let navigate: jest.Mock;
  let projectIds: string[];
  let configState: Config;

  beforeEach(() => {
    ProjectsStore.init();
    const initialData = initializeOrg();
    navigate = jest.fn();
    projectIds = [];
    ProjectsStore.loadInitialData(initialData.projects);
    configState = ConfigStore.getState();
  });

  afterEach(() => {
    ProjectsStore.reset();
    jest.resetAllMocks();
    ConfigStore.loadInitialData(configState);
  });

  it('should get project from query parameters', () => {
    projectIds = ['2'];
    navigateTo('/settings/:projectId/alert', navigate, projectIds);
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith('/settings/project-slug/alert');
  });

  it('should get project id from query parameters', () => {
    projectIds = ['2'];
    navigateTo(
      '/organizations/albertos-apples/performance/?project=:project#performance-sidequest',
      navigate,
      projectIds
    );
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith(
      '/organizations/albertos-apples/performance/?project=2#performance-sidequest'
    );
  });

  it('should get project and project id from query parameters', () => {
    projectIds = ['2'];
    navigateTo(
      '/settings/:projectId/alert?project=:project#performance-sidequest',
      navigate,
      projectIds
    );
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith(
      '/settings/project-slug/alert?project=2#performance-sidequest'
    );
  });

  it('should open modal if the store is somehow missing selected projectId', () => {
    projectIds = ['911'];
    navigateTo('/settings/:projectId/alert', navigate, projectIds);
    expect(openModal).toHaveBeenCalled();
  });

  it('should open modal when no project is selected', () => {
    navigateTo('/settings/:projectId/alert', navigate, projectIds);
    expect(openModal).toHaveBeenCalled();
  });

  it('should open modal when no project id is selected', () => {
    navigateTo(
      '/organizations/albertos-apples/performance/?project=:project#performance-sidequest',
      navigate,
      projectIds
    );
    expect(openModal).toHaveBeenCalled();
  });

  it('should open modal if more than one project is selected', () => {
    projectIds = ['1', '2', '3'];
    navigateTo('/settings/:projectId/alert', navigate, projectIds);
    expect(openModal).toHaveBeenCalled();
  });

  it('should not open modal if url does not require project id', () => {
    navigateTo('/settings/alert', navigate, projectIds);
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith('/settings/alert');
  });

  it('should open modal for orgId', () => {
    navigateTo('/settings/:orgId', navigate, projectIds);
    expect(openModal).toHaveBeenCalled();
  });

  it('normalizes URLs for customer domains', () => {
    ConfigStore.set('customerDomain', {
      subdomain: 'albertos-apples',
      organizationUrl: 'https://albertos-apples.sentry.io',
      sentryUrl: 'https://sentry.io',
    });
    navigateTo('/settings/org-slug/projects/', navigate, projectIds);
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith('/settings/projects/');

    projectIds = ['2'];
    navigateTo('/settings/org-slug/projects/:projectId/alerts/', navigate, projectIds);
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith('/settings/projects/project-slug/alerts/');
  });

  it('should open modal for teamId and require both org and team context', () => {
    navigateTo('/settings/:orgId/teams/:teamId/settings/', navigate, projectIds);
    expect(openModal).toHaveBeenCalled();

    const modalFactory = jest.mocked(openModal).mock.calls[0]?.[0];
    if (!modalFactory) {
      throw new Error('Expected openModal to be called with a renderer');
    }

    const modal = modalFactory({closeModal: jest.fn()} as any);
    if (!isValidElement<{needOrg: boolean; needTeam: boolean}>(modal)) {
      throw new Error('Expected modalFactory to return a React element');
    }
    expect(modal.props.needOrg).toBe(true);
    expect(modal.props.needTeam).toBe(true);
  });

  it('preserves query parameters in path object', () => {
    projectIds = ['2'];
    navigateTo(
      {
        pathname: '/settings/:projectId/alert?project=:project#performance-sidequest',
        query: {referrer: 'onboarding_task'},
      },
      navigate,
      projectIds
    );
    expect(openModal).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledWith({
      pathname: '/settings/project-slug/alert',
      search: '?project=2%23performance-sidequest&referrer=onboarding_task',
    });
  });
});
