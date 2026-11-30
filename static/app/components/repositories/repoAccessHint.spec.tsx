import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';

import {RepoAccessHint} from './repoAccessHint';

describe('RepoAccessHint', () => {
  const organization = OrganizationFixture();

  afterEach(() => {
    ConfigStore.set('customerDomain', null);
  });

  it('links to the organization repositories page in a new tab', () => {
    render(<RepoAccessHint />, {organization});

    const link = screen.getByRole('link', {
      name: 'Check which repositories Sentry can access',
    });
    expect(link).toHaveAttribute('href', '/settings/org-slug/repos/');
    expect(link).toHaveAttribute('target', '_blank');
  });

  it('drops the organization slug from the link on customer domains', () => {
    ConfigStore.set('customerDomain', {
      subdomain: 'org-slug',
      organizationUrl: 'https://org-slug.sentry.io',
      sentryUrl: 'https://sentry.io',
    });

    render(<RepoAccessHint />, {organization});

    expect(
      screen.getByRole('link', {name: 'Check which repositories Sentry can access'})
    ).toHaveAttribute('href', '/settings/repos/');
  });
});
