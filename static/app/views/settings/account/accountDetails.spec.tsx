import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserDetailsFixture} from 'sentry-fixture/userDetails';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import {UserDropdown} from 'sentry/views/navigation/primary/userDropdown';
import {SettingsSecondaryNavigation} from 'sentry/views/navigation/secondary/sections/settings/settingsSecondaryNavigation';
import {SecondaryNavigationContextProvider} from 'sentry/views/navigation/secondaryNavigationContext';

import AccountDetails from './accountDetails';

function mockUserDetails(params?: any) {
  MockApiClient.clearMockResponses();

  MockApiClient.addMockResponse({
    url: '/users/me/',
    method: 'GET',
    body: UserDetailsFixture(params),
  });
}

describe('AccountDetails', () => {
  beforeEach(() => {
    mockUserDetails();
  });

  it('renders', async () => {
    render(<AccountDetails />);

    expect(await screen.findByRole('textbox', {name: 'Name'})).toBeEnabled();

    expect(screen.getByRole('checkbox', {name: 'Use a 24-hour clock'})).toBeEnabled();
    expect(screen.getByRole('radiogroup', {name: 'Avatar Type'})).toBeEnabled();
  });

  it('has username field if it is different than email', async () => {
    mockUserDetails({username: 'different@example.com'});
    render(<AccountDetails />);

    expect(await screen.findByRole('textbox', {name: 'Username'})).toBeEnabled();
  });

  describe('Managed User', () => {
    it('does not have password fields', async () => {
      mockUserDetails({isManaged: true});
      render(<AccountDetails />);

      expect(await screen.findByRole('textbox', {name: 'Name'})).toBeEnabled();
      expect(screen.queryByRole('textbox', {name: 'Password'})).not.toBeInTheDocument();
    });

    it('has disabled username field if it is different than email', async () => {
      mockUserDetails({isManaged: true, username: 'different@example.com'});
      render(<AccountDetails />);

      expect(await screen.findByRole('textbox', {name: 'Username'})).toBeDisabled();
    });
  });

  describe('Theme', () => {
    it('toggles between light and dark and removes the theme class from body', async () => {
      const mockUserUpdate = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture(),
      });
      render(<AccountDetails />);

      expect(await screen.findByLabelText('Theme')).toBeInTheDocument();
      // Emulate the page being loaded with a light theme
      document.body.classList.add('theme-light');

      await userEvent.click(screen.getByText('Light'));
      await userEvent.click(await screen.findByRole('option', {name: 'Dark'}));

      await waitFor(() => {
        expect(mockUserUpdate).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {theme: 'dark'}}})
        );
      });
      expect(document.body).not.toHaveClass('theme-light');
    });

    it('shows the theme picked from the user menu', async () => {
      const user = UserDetailsFixture();
      const darkUser = UserDetailsFixture({options: {...user.options, theme: 'dark'}});
      ConfigStore.set('user', user);
      MockApiClient.addMockResponse({url: '/users/me/', method: 'PUT', body: darkUser});
      render(
        <div>
          <UserDropdown />
          <AccountDetails />
        </div>
      );

      expect(await screen.findByText('Light')).toBeInTheDocument();

      MockApiClient.addMockResponse({url: '/users/me/', method: 'GET', body: darkUser});

      await userEvent.click(screen.getByRole('button', {name: user.email}));
      await userEvent.hover(screen.getByRole('menuitem', {name: 'Preferences'}));
      await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Dark'}));

      expect(await screen.findByText('Dark')).toBeInTheDocument();
      expect(screen.queryByText('Light')).not.toBeInTheDocument();
    });
  });

  describe('Experimental dark mode', () => {
    const organization = OrganizationFixture({features: ['theme-variants']});

    it('is hidden without theme-variants', async () => {
      render(<AccountDetails />, {organization: OrganizationFixture()});

      expect(await screen.findByLabelText('Theme')).toBeInTheDocument();
      expect(
        screen.queryByRole('checkbox', {name: 'Use experimental dark mode'})
      ).not.toBeInTheDocument();
    });

    it('shows below the theme field and reflects the saved theme', async () => {
      mockUserDetails({
        options: {...UserDetailsFixture().options, themeVariantDark: 'midnight'},
      });
      render(<AccountDetails />, {organization});

      expect(await screen.findByLabelText('Theme')).toBeInTheDocument();
      expect(
        screen.getByRole('checkbox', {name: 'Use experimental dark mode'})
      ).toBeChecked();
    });

    it('switches the dark theme between default and midnight', async () => {
      const user = UserDetailsFixture();
      ConfigStore.set('user', user);
      const enable = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture({
          options: {...user.options, themeVariantDark: 'midnight'},
        }),
      });
      render(<AccountDetails />, {organization});

      const toggle = await screen.findByRole('checkbox', {
        name: 'Use experimental dark mode',
      });
      expect(toggle).not.toBeChecked();

      await userEvent.click(toggle);
      await waitFor(() =>
        expect(enable).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {themeVariantDark: 'midnight'}}})
        )
      );
      await waitFor(() =>
        expect(ConfigStore.get('user').options.themeVariantDark).toBe('midnight')
      );

      const disable = MockApiClient.addMockResponse({
        url: '/users/me/',
        method: 'PUT',
        body: UserDetailsFixture({
          options: {...user.options, themeVariantDark: 'default'},
        }),
      });
      await userEvent.click(toggle);
      await waitFor(() =>
        expect(disable).toHaveBeenCalledWith(
          '/users/me/',
          expect.objectContaining({data: {options: {themeVariantDark: 'default'}}})
        )
      );
    });

    it('does not add an Appearance page to the account navigation', async () => {
      render(
        <SecondaryNavigationContextProvider>
          <SettingsSecondaryNavigation />
        </SecondaryNavigationContextProvider>,
        {
          organization,
          initialRouterConfig: {location: {pathname: '/settings/account/details/'}},
        }
      );

      expect(await screen.findByRole('link', {name: 'Security'})).toBeInTheDocument();
      expect(screen.queryByRole('link', {name: 'Appearance'})).not.toBeInTheDocument();
    });
  });
});
