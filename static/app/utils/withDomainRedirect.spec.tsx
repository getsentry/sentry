import {Outlet, useParams} from 'react-router';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';
import {setWindowLocation} from 'sentry-test/utils';

import {translateSentryRoute} from 'sentry/router/translateSentryRoute';
import {ConfigStore} from 'sentry/stores/configStore';
import type {Config} from 'sentry/types/system';

import {testableWindowLocation} from './testableWindowLocation';
import {withDomainRedirect} from './withDomainRedirect';

const mockDeployPreviewConfig = jest.fn();

jest.mock('sentry/constants', () => {
  const sentryConstants = jest.requireActual('sentry/constants');
  return {
    ...sentryConstants,
    get DEPLOY_PREVIEW_CONFIG() {
      return mockDeployPreviewConfig();
    },
  };
});

describe('withDomainRedirect', () => {
  function MyComponent() {
    const params = useParams();
    return <div>Org slug: {params.orgId ?? 'no org slug'}</div>;
  }

  function ProjectOutlet() {
    return <Outlet />;
  }

  let configState: Config;

  beforeEach(() => {
    setWindowLocation(
      'http://localhost:3000/organizations/albertos-apples/issues/?q=123#hash'
    );

    configState = ConfigStore.getState();
    ConfigStore.loadInitialData({
      ...configState,
      features: new Set(),
      customerDomain: {
        subdomain: 'albertos-apples',
        organizationUrl: 'https://albertos-apples.sentry.io',
        sentryUrl: 'https://sentry.io',
      },
      links: {
        organizationUrl: undefined,
        regionUrl: undefined,
        sentryUrl: 'https://sentry.io',
      },
    });
  });

  afterEach(() => {
    jest.resetAllMocks();
    ConfigStore.loadInitialData(configState);
  });

  it('renders MyComponent in non-customer domain world', () => {
    ConfigStore.loadInitialData({
      ...configState,
      customerDomain: null,
      links: {
        organizationUrl: undefined,
        regionUrl: undefined,
        sentryUrl: 'https://sentry.io',
      },
    });
    const WrappedComponent = withDomainRedirect(MyComponent);
    render(<WrappedComponent />, {
      initialRouterConfig: {
        location: {pathname: '/organizations/albertos-apples/issues/', query: {q: '123'}},
        route: '/organizations/:orgId/issues/',
      },
    });

    expect(screen.getByText('Org slug: albertos-apples')).toBeInTheDocument();
  });

  it('reloads at sentryUrl on an organization slug mismatch', () => {
    ConfigStore.set('features', new Set(['system:multi-region']));
    const organization = OrganizationFixture({slug: 'bobs-bagels'});
    const WrappedComponent = withDomainRedirect(MyComponent);
    const {container} = render(<WrappedComponent />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/albertos-apples/issues/', query: {q: '123'}},
        route: '/organizations/:orgId/issues/',
      },
    });

    expect(container).toBeEmptyDOMElement();
    expect(testableWindowLocation.replace).toHaveBeenCalledTimes(1);
    expect(testableWindowLocation.replace).toHaveBeenCalledWith(
      'https://sentry.io/organizations/albertos-apples/issues/?q=123#hash'
    );
  });

  it('strips the organization prefix instead of reloading on a deploy preview', async () => {
    mockDeployPreviewConfig.mockReturnValue({
      branch: 'feature-branch',
      commitSha: 'abc123',
      githubOrg: 'getsentry',
      githubRepo: 'sentry',
    });
    ConfigStore.set('features', new Set(['system:multi-region']));
    ConfigStore.set('customerDomain', {
      subdomain: 'sentry-abc123',
      organizationUrl: 'https://sentry-abc123.sentry.io',
      sentryUrl: 'https://sentry.io',
    });
    const {router} = render(<Outlet />, {
      organization: OrganizationFixture({slug: 'albertos-apples'}),
      initialRouterConfig: {
        location: {pathname: '/organizations/albertos-apples/issues/?q=1#section'},
        route: '/',
        children: [
          translateSentryRoute({
            path: '/issues/',
            withOrgPath: true,
            component: MyComponent,
          }),
          {path: '/issues/', element: <MyComponent />},
        ],
      },
    });

    await waitFor(() =>
      expect(router.location).toMatchObject({
        pathname: '/issues/',
        search: '?q=1',
        hash: '#section',
      })
    );
    expect(testableWindowLocation.replace).not.toHaveBeenCalled();
  });

  it('redirects to sentryUrl on missing customer domain feature', () => {
    const organization = OrganizationFixture({slug: 'albertos-apples'});

    const WrappedComponent = withDomainRedirect(MyComponent);
    const {container} = render(<WrappedComponent />, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/organizations/albertos-apples/issues/', query: {q: '123'}},
        route: '/organizations/:orgId/issues/',
      },
    });

    expect(container).toBeEmptyDOMElement();
    expect(testableWindowLocation.replace).toHaveBeenCalledTimes(1);
    expect(testableWindowLocation.replace).toHaveBeenCalledWith(
      'https://sentry.io/organizations/albertos-apples/issues/?q=123#hash'
    );
  });

  it.each([
    {
      parentPattern: '/projects/',
      withOrgPath: true,
      pathname: '/organizations/albertos-apples/projects/a%2Fb/attributes/c%3Fd/',
      destination: '/projects/a%2Fb/attributes/c%3Fd/',
      subdomain: 'albertos-apples',
    },
    {
      parentPattern: '/settings/:orgId/projects/',
      pathname: '/settings/albertos-apples/projects/a%2Fb/attributes/c%3Fd/',
      destination: '/settings/projects/a%2Fb/attributes/c%3Fd/',
      subdomain: '',
    },
  ])(
    'replaces $parentPattern on the same domain and keeps encoded leaf params',
    async ({parentPattern, pathname, destination, subdomain, withOrgPath}) => {
      ConfigStore.set('features', new Set(subdomain ? ['system:multi-region'] : []));
      ConfigStore.set('customerDomain', {
        organizationUrl: 'https://sentry.io',
        sentryUrl: 'https://sentry.io',
        subdomain,
      });
      const organization = OrganizationFixture({slug: 'albertos-apples'});
      const {router} = render(<Outlet />, {
        organization,
        initialRouterConfig: {
          location: {pathname: `${pathname}?q=:projectId#attributes`},
          route: '/',
          children: [
            translateSentryRoute({
              path: parentPattern,
              withOrgPath,
              component: withOrgPath ? ProjectOutlet : withDomainRedirect(ProjectOutlet),
              children: [{path: ':projectId/attributes/:attributeId/'}],
            }),
            {path: '*', element: <MyComponent />},
          ],
        },
      });

      await waitFor(() =>
        expect(router.location).toMatchObject({
          pathname: destination,
          search: '?q=:projectId',
          hash: '#attributes',
        })
      );
      expect(router.historyAction).toBe('REPLACE');
      expect(testableWindowLocation.replace).not.toHaveBeenCalled();
    }
  );

  it('keeps the encoded splat and URL suffix when stripping the organization prefix', async () => {
    ConfigStore.set('features', new Set(['system:multi-region']));
    const {router} = render(<Outlet />, {
      organization: OrganizationFixture({slug: 'albertos-apples'}),
      initialRouterConfig: {
        location: {
          pathname:
            '/organizations/albertos-apples/scraps/foo%3Fbar/baz%23qux/?q=1#section',
        },
        route: '/',
        children: [
          translateSentryRoute({
            path: '/scraps/*',
            withOrgPath: true,
            component: ProjectOutlet,
          }),
          {path: '/scraps/*', element: <MyComponent />},
        ],
      },
    });

    await waitFor(() =>
      expect(router.location).toMatchObject({
        pathname: '/scraps/foo%3Fbar/baz%23qux/',
        search: '?q=1',
        hash: '#section',
      })
    );
    expect(router.historyAction).toBe('REPLACE');
  });

  it('does not redirect when :orgId is not present in the routes', () => {
    ConfigStore.set('features', new Set(['system:multi-region']));
    const organization = OrganizationFixture({slug: 'albertos-apples'});

    const pathname = '/settings/account/notifications/reports/';
    const {router} = render(<Outlet />, {
      organization,
      initialRouterConfig: {
        location: {pathname},
        route: '/',
        children: [
          translateSentryRoute({
            path: pathname,
            component: withDomainRedirect(MyComponent),
          }),
        ],
      },
    });

    expect(screen.getByText('Org slug: no org slug')).toBeInTheDocument();
    expect(router.location.pathname).toBe(pathname);
    expect(router.historyAction).toBe('POP');
  });
});
