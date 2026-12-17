import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {ProjectsStore} from 'sentry/stores/projectsStore';
import type {OnboardingSelectedSDK} from 'sentry/types/onboarding';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {useCreateProject} from './useCreateProject';

const platform: OnboardingSelectedSDK = {
  key: 'javascript-nextjs',
  language: 'javascript',
  link: 'https://docs.sentry.io/platforms/javascript/guides/nextjs/',
  name: 'Next.js',
  type: 'framework',
  category: 'browser',
};

describe('useCreateProject', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture({slug: 'my-project'});
  let reloadOrgRequest: jest.Mock;

  beforeEach(() => {
    reloadOrgRequest = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/`,
      body: organization,
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [],
    });
    jest.spyOn(ProjectsStore, 'onCreateSuccess');
  });

  it('POSTs to /organizations/{org}/projects/ when no team slug is given', async () => {
    const mockCreate = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/`,
      method: 'POST',
      body: project,
    });

    const {result} = renderHookWithProviders(() => useCreateProject(), {organization});

    result.current.mutate({platform, name: 'my-project'});

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
    expect(ProjectsStore.onCreateSuccess).toHaveBeenCalledWith(project);
    await waitFor(() => expect(reloadOrgRequest).toHaveBeenCalled());
  });

  it('POSTs to /teams/{org}/{team}/projects/ when a team slug is provided', async () => {
    const mockCreate = MockApiClient.addMockResponse({
      url: `/teams/${organization.slug}/my-team/projects/`,
      method: 'POST',
      body: project,
    });

    const {result} = renderHookWithProviders(() => useCreateProject(), {organization});

    result.current.mutate({platform, name: 'my-project', firstTeamSlug: 'my-team'});

    await waitFor(() => expect(mockCreate).toHaveBeenCalled());
  });

  describe('when the response is lost', () => {
    const createUrl = `/teams/${organization.slug}/my-team/projects/`;
    const variables = {platform, name: 'my-project', firstTeamSlug: 'my-team'};
    const existingProject = ProjectFixture({id: '1', name: 'my-project'});
    const newProject = ProjectFixture({
      id: '2',
      name: 'my-project',
      slug: 'my-project-1',
    });

    function lostResponse(status?: number) {
      const error = new RequestError('POST', createUrl, new Error('Failed to fetch'));
      error.status = status;
      return Promise.reject(error);
    }

    function mockProjects(body: unknown) {
      return MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/projects/`,
        body,
        match: [MockApiClient.matchQuery({query: 'my-project'})],
      });
    }

    beforeEach(() => {
      // Same name as the new project, as when creating a second "python".
      ProjectsStore.loadInitialData([existingProject]);
    });

    it('uses the project if it was created anyway', async () => {
      const mockCreate = MockApiClient.addMockResponse({
        url: createUrl,
        method: 'POST',
        // The body was lost, not the status.
        body: () => lostResponse(201),
      });
      mockProjects([existingProject, newProject]);

      const {result} = renderHookWithProviders(() => useCreateProject(), {organization});
      result.current.mutate(variables);

      await waitFor(() => expect(result.current.data).toEqual(newProject));
      expect(mockCreate).toHaveBeenCalledTimes(1);
    });

    it('sends the request again if the project was not created', async () => {
      const responses = [lostResponse, () => newProject];
      MockApiClient.addMockResponse({
        url: createUrl,
        method: 'POST',
        body: () => responses.shift()!(),
      });
      mockProjects([existingProject]);

      const {result} = renderHookWithProviders(() => useCreateProject(), {organization});
      result.current.mutate(variables);

      await waitFor(() => expect(result.current.data).toEqual(newProject));
    });

    it('does not send the request again if it cannot check for the project', async () => {
      const mockCreate = MockApiClient.addMockResponse({
        url: createUrl,
        method: 'POST',
        body: () => lostResponse(),
      });
      mockProjects(() => Promise.reject(new Error('offline')));

      const {result} = renderHookWithProviders(() => useCreateProject(), {organization});
      result.current.mutate(variables);

      await waitFor(() => expect(result.current.isError).toBe(true));
      expect(mockCreate).toHaveBeenCalledTimes(1);
    });
  });
});
