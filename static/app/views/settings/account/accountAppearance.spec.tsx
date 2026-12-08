import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserDetailsFixture} from 'sentry-fixture/userDetails';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {SettingsSecondaryNavigation} from 'sentry/views/navigation/secondary/sections/settings/settingsSecondaryNavigation';
import {SecondaryNavigationContextProvider} from 'sentry/views/navigation/secondaryNavigationContext';

import AccountAppearance from './accountAppearance';
import AccountDetails from './accountDetails';

function renderAccountNavigation(features: string[]) {
  render(
    <SecondaryNavigationContextProvider>
      <SettingsSecondaryNavigation />
    </SecondaryNavigationContextProvider>,
    {
      organization: OrganizationFixture({features}),
      initialRouterConfig: {location: {pathname: '/settings/account/details/'}},
    }
  );
}

describe('AccountAppearance', () => {
  const user = UserDetailsFixture();

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    ConfigStore.set('user', user);
    MockApiClient.addMockResponse({url: '/users/me/', method: 'GET', body: user});
  });

  describe('without theme-variants', () => {
    const organization = OrganizationFixture();

    it('does not show Appearance in the account navigation', async () => {
      renderAccountNavigation([]);

      expect(await screen.findByRole('link', {name: 'Security'})).toBeInTheDocument();
      expect(screen.queryByRole('link', {name: 'Appearance'})).not.toBeInTheDocument();
    });

    it('renders a not found page', () => {
      render(<AccountAppearance />, {organization});

      expect(screen.getByText('Page Not Found')).toBeInTheDocument();
      expect(screen.queryByLabelText('Theme')).not.toBeInTheDocument();
      expect(
        screen.queryByRole('checkbox', {name: 'Use experimental theme'})
      ).not.toBeInTheDocument();
    });

    it('keeps the theme field in Account Details', async () => {
      render(<AccountDetails />, {organization});

      expect(await screen.findByLabelText('Theme')).toBeInTheDocument();
    });
  });

  describe('with theme-variants', () => {
    const organization = OrganizationFixture({features: ['theme-variants']});

    it('shows Appearance in the account navigation', async () => {
      renderAccountNavigation(['theme-variants']);

      expect(await screen.findByRole('link', {name: 'Appearance'})).toHaveAttribute(
        'href',
        '/settings/account/appearance/'
      );
    });

    it('shows the experimental theme toggle off by default', () => {
      render(<AccountAppearance />, {organization});

      expect(
        screen.getByRole('checkbox', {name: 'Use experimental theme'})
      ).not.toBeChecked();
    });

    it('shows the experimental theme toggle on when Midnight is saved', () => {
      ConfigStore.set(
        'user',
        UserDetailsFixture({options: {...user.options, themeVariantDark: 'midnight'}})
      );
      render(<AccountAppearance />, {organization});

      expect(
        screen.getByRole('checkbox', {name: 'Use experimental theme'})
      ).toBeChecked();
    });

    it('saves Midnight as the dark theme when the toggle is turned on', async () => {
      const mockUserUpdate = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture({
          options: {...user.options, themeVariantDark: 'midnight'},
        }),
      });
      render(<AccountAppearance />, {organization});

      await userEvent.click(
        screen.getByRole('checkbox', {name: 'Use experimental theme'})
      );

      await waitFor(() => {
        expect(mockUserUpdate).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {themeVariantDark: 'midnight'}}})
        );
      });
      expect(ConfigStore.get('user').options.themeVariantDark).toBe('midnight');
    });

    it('saves the default dark theme when the toggle is turned off', async () => {
      ConfigStore.set(
        'user',
        UserDetailsFixture({options: {...user.options, themeVariantDark: 'midnight'}})
      );
      const mockUserUpdate = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture({
          options: {...user.options, themeVariantDark: 'default'},
        }),
      });
      render(<AccountAppearance />, {organization});

      await userEvent.click(
        screen.getByRole('checkbox', {name: 'Use experimental theme'})
      );

      await waitFor(() => {
        expect(mockUserUpdate).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {themeVariantDark: 'default'}}})
        );
      });
      expect(ConfigStore.get('user').options.themeVariantDark).toBe('default');
    });

    it('saves the theme option', async () => {
      const mockUserUpdate = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture({options: {...user.options, theme: 'dark'}}),
      });
      render(<AccountAppearance />, {organization});

      expect(screen.getByRole('heading', {name: 'Appearance'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('combobox', {name: 'Theme'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Dark'}));

      await waitFor(() => {
        expect(mockUserUpdate).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {theme: 'dark'}}})
        );
      });
      expect(ConfigStore.get('user').options.theme).toBe('dark');
    });

    it('links to Appearance instead of the theme field in Account Details', async () => {
      render(<AccountDetails />, {organization});

      expect(await screen.findByRole('link', {name: 'Appearance'})).toHaveAttribute(
        'href',
        '/settings/account/appearance/'
      );
      expect(screen.getByLabelText('Language')).toBeInTheDocument();
      expect(screen.queryByLabelText('Theme')).not.toBeInTheDocument();
    });
  });
});
