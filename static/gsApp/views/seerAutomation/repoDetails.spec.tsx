import {OrganizationFixture} from 'sentry-fixture/organization';
import {RepositoryFixture} from 'sentry-fixture/repository';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import SeerRepoDetails from './repoDetails';

describe('SeerRepoDetails', () => {
  it('returns to the latest repository filters when the drawer closes', async () => {
    const organization = OrganizationFixture({features: ['seat-based-seer-enabled']});
    const repo = RepositoryFixture({
      provider: {id: 'integrations:github', name: 'GitHub'},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/repos/${repo.id}/`,
      body: repo,
    });

    const listPath = `/settings/${organization.slug}/seer/repos/`;
    const pathname = `${listPath}${repo.id}/`;
    const {router} = render(<SeerRepoDetails />, {
      organization,
      initialRouterConfig: {
        route: `${listPath}:repoId/`,
        location: {pathname, query: {query: 'app'}},
      },
    });

    expect(await screen.findByRole('link', {name: repo.name})).toBeInTheDocument();
    act(() => router.navigate(`${pathname}?query=backend`));
    await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));

    expect(router.location).toMatchObject({
      pathname: listPath,
      query: {query: 'backend'},
    });
  });
});
