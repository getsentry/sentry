import {initializeOrg} from 'sentry-test/initializeOrg';
import {render, screen} from 'sentry-test/reactTestingLibrary';

import {ConfigStore} from 'sentry/stores/configStore';
import ProjectSecurityHeaders from 'sentry/views/settings/projectSecurityHeaders';

describe('ProjectSecurityHeaders', () => {
  const {organization, project} = initializeOrg();
  const keysUrl = `/projects/${organization.slug}/${project.slug}/keys/`;

  const initialRouterConfig = {
    location: {
      pathname: `/settings/${organization.slug}/projects/${project.slug}/security-headers/`,
    },
    route: '/settings/:orgId/projects/:projectId/security-headers/',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({url: keysUrl, method: 'GET', body: []});
  });

  afterEach(() => {
    ConfigStore.set('customerDomain', null);
  });

  it.each(['shared', 'organization'])(
    'links to the CSP instructions on the %s domain',
    async domain => {
      const isOrgDomain = domain === 'organization';
      if (isOrgDomain) {
        ConfigStore.set('customerDomain', {
          subdomain: organization.slug,
          organizationUrl: `https://${organization.slug}.sentry.io`,
          sentryUrl: 'https://sentry.io',
        });
      }
      const basePath = `/settings/${isOrgDomain ? '' : `${organization.slug}/`}projects/${project.slug}/security-headers/`;

      render(<ProjectSecurityHeaders />, {
        organization,
        initialRouterConfig: {
          route: isOrgDomain
            ? '/settings/projects/:projectId/security-headers/'
            : initialRouterConfig.route,
          location: {pathname: basePath},
        },
      });

      expect(await screen.findByRole('button', {name: 'Instructions'})).toHaveAttribute(
        'href',
        `${basePath}csp/`
      );
    }
  );

  it('renders', async () => {
    render(<ProjectSecurityHeaders />, {organization, initialRouterConfig});

    // Panel heading
    expect(await screen.findByText('Additional Configuration')).toBeInTheDocument();
  });

  it('renders loading error', async () => {
    MockApiClient.addMockResponse({
      url: keysUrl,
      method: 'GET',
      statusCode: 400,
      body: {},
    });
    render(<ProjectSecurityHeaders />, {organization, initialRouterConfig});

    expect(
      await screen.findByText('There was an error loading data.')
    ).toBeInTheDocument();
  });
});
