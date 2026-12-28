import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {RouteConfigProvider} from 'sentry/router/routeConfigContext';
import {buildRoutes} from 'sentry/router/routes';
import {ConfigStore} from 'sentry/stores/configStore';
import {showIntercom} from 'sentry/utils/intercom';

import {NotFound} from './notFound';

jest.mock('sentry/utils/intercom', () => ({showIntercom: jest.fn()}));

describe('NotFound', () => {
  const organization = OrganizationFixture({slug: 'org-slug'});

  beforeEach(() => {
    ConfigStore.set('supportEmail', 'support@example.com');
    ConfigStore.set('intercomAppId', 'app-id');
    ConfigStore.set('customerDomain', null);
  });

  it('returns to issues and opens support chat by default', async () => {
    render(<NotFound />, {organization});

    expect(screen.getByRole('button', {name: 'Return to issues'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Chat with support'}));
    expect(showIntercom).toHaveBeenCalledWith('org-slug');
  });

  it('returns to the given page', () => {
    render(<NotFound returnTo={{label: 'Return to replays', to: '/replays/'}} />, {
      organization,
    });

    expect(screen.getByRole('button', {name: 'Return to replays'})).toHaveAttribute(
      'href',
      '/replays/'
    );
    expect(
      screen.queryByRole('button', {name: 'Return to issues'})
    ).not.toBeInTheDocument();
  });

  it('suggests the closest page to the current URL', () => {
    render(
      <RouteConfigProvider value={buildRoutes()}>
        <NotFound />
      </RouteConfigProvider>,
      {
        organization,
        initialRouterConfig: {location: {pathname: '/settings/account/securty/'}},
      }
    );

    expect(
      screen.getByRole('button', {name: 'Go to /settings/account/security/'})
    ).toHaveAttribute('href', '/settings/account/security/');
  });

  it('does not rewrite the suggested page on customer domains', () => {
    ConfigStore.set('customerDomain', {
      subdomain: 'org-slug',
      organizationUrl: 'https://org-slug.sentry.io',
      sentryUrl: 'https://sentry.io',
    });
    render(
      <RouteConfigProvider value={[{path: '/settings/members/'}]}>
        <NotFound />
      </RouteConfigProvider>,
      {organization, initialRouterConfig: {location: {pathname: '/settings/membrs/'}}}
    );

    expect(
      screen.getByRole('button', {name: 'Go to /settings/members/'})
    ).toHaveAttribute('href', '/settings/members/');
  });

  it('falls back to the server redirect and email without an organization', () => {
    render(<NotFound />, {organization: null});

    expect(screen.getByRole('button', {name: 'Return to Sentry'})).toHaveAttribute(
      'href',
      '/'
    );
    expect(screen.getByRole('button', {name: 'Email support'})).toHaveAttribute(
      'href',
      'mailto:support@example.com'
    );
  });

  it('offers email when Intercom is not configured', () => {
    ConfigStore.set('intercomAppId', undefined);
    render(<NotFound />, {organization});

    expect(screen.getByRole('button', {name: 'Email support'})).toHaveAttribute(
      'href',
      'mailto:support@example.com'
    );
  });

  it('links to GitHub when no support email is configured', () => {
    ConfigStore.set('supportEmail', '');
    render(<NotFound />, {organization});

    expect(screen.getByRole('button', {name: 'Open a GitHub issue'})).toHaveAttribute(
      'href',
      'https://github.com/getsentry/sentry/issues/new/choose'
    );
  });
});
