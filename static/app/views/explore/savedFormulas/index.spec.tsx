import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import SavedFormulasView from './index';

describe('SavedFormulasView', () => {
  const organization = OrganizationFixture({features: ['explore-saved-formulas']});

  it('filters formulas by name and creator', async () => {
    const allRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/formulas/',
      body: [],
    });
    const nameRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/formulas/',
      match: [MockApiClient.matchQuery({name: 'apdex'})],
      body: [],
    });
    const prebuiltRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/formulas/',
      match: [MockApiClient.matchQuery({name: 'apdex', prebuilt: true})],
      body: [],
    });

    const {router} = render(<SavedFormulasView />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/org-slug/explore/saved-formulas/'},
      },
    });

    await waitFor(() => expect(allRequest).toHaveBeenCalled());

    await userEvent.type(
      screen.getByPlaceholderText('Search formulas by name'),
      'apdex{Enter}'
    );
    await waitFor(() => expect(router.location.query).toEqual({query: 'apdex'}));
    await waitFor(() => expect(nameRequest).toHaveBeenCalled());

    await userEvent.click(screen.getByRole('radio', {name: 'Sentry'}));
    await waitFor(() =>
      expect(router.location.query).toEqual({query: 'apdex', creator: 'sentry'})
    );
    await waitFor(() => expect(prebuiltRequest).toHaveBeenCalled());
  });
});
