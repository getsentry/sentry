import {Fragment} from 'react';
import {Outlet} from 'react-router';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import {SeerExplorerChatStateProvider} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from 'sentry/views/seerExplorer/seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {useAutoOpenSeerExplorer} from './useAutoOpenSeerExplorer';

function mockViewportWidth(width: number) {
  window.matchMedia = jest.fn().mockImplementation((query: string) => {
    const minWidth = /min-width:\s*(\d+)px/.exec(query)?.[1];
    return {
      matches: minWidth === undefined ? false : width >= Number(minWidth),
      media: query,
      onchange: null,
      addListener: jest.fn(),
      removeListener: jest.fn(),
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      dispatchEvent: jest.fn(),
    };
  });
}

function SeerProviders({children}: {children?: React.ReactNode}) {
  return (
    <SeerExplorerSessionsProvider>
      <SeerExplorerChatStateProvider>
        <PictureInPictureProvider>
          <SeerExplorerContextProvider>{children}</SeerExplorerContextProvider>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
}

function AutoOpenPage() {
  useAutoOpenSeerExplorer();
  return null;
}

function SeerState() {
  const {isOpen, hideSidebar, markSidebarInteracted, toggleSeerExplorer} =
    useSeerExplorerContext();
  return (
    <Fragment>
      <button type="button" onClick={toggleSeerExplorer}>
        {isOpen ? 'seer open' : 'seer closed'}
      </button>
      <button type="button" onClick={hideSidebar}>
        pop out
      </button>
      <button type="button" onClick={markSidebarInteracted}>
        use seer
      </button>
    </Fragment>
  );
}

function TestPage({showPage = true}: {showPage?: boolean}) {
  return (
    <Fragment>
      {showPage ? <AutoOpenPage /> : null}
      <SeerState />
    </Fragment>
  );
}

describe('useAutoOpenSeerExplorer', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: ['seer-explorer', 'seer-explorer-auto-open'],
  });

  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    mockViewportWidth(1440);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/runs/`,
      body: [],
    });
  });

  it('opens the sidebar on a wide viewport', async () => {
    render(<TestPage />, {organization, additionalWrapper: SeerProviders});

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('does not open on a narrow viewport', async () => {
    mockViewportWidth(390);
    render(<TestPage />, {organization, additionalWrapper: SeerProviders});

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('does not open without the feature flag', async () => {
    render(<TestPage />, {
      organization: OrganizationFixture({
        openMembership: true,
        hideAiFeatures: false,
        features: ['seer-explorer'],
      }),
      additionalWrapper: SeerProviders,
    });

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('stays closed on later pages after the user closes it', async () => {
    const {rerender} = render(<TestPage />, {
      organization,
      additionalWrapper: SeerProviders,
    });

    await userEvent.click(await screen.findByRole('button', {name: 'seer open'}));
    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    // Leave the page and come back: the dismissal outlives the page.
    rerender(<TestPage showPage={false} />);
    rerender(<TestPage />);

    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('does not count popping the panel out as a dismissal', async () => {
    const {rerender} = render(<TestPage />, {
      organization,
      additionalWrapper: SeerProviders,
    });

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'pop out'}));
    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    rerender(<TestPage showPage={false} />);
    rerender(<TestPage />);

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('clears the dismissal when the user opens the panel again', async () => {
    localStorage.setItem('seer-explorer-sidebar-auto-open-dismissed', 'true');
    render(<TestPage />, {organization, additionalWrapper: SeerProviders});

    await userEvent.click(await screen.findByRole('button', {name: 'seer closed'}));

    expect(screen.getByRole('button', {name: 'seer open'})).toBeInTheDocument();
    expect(localStorage.getItem('seer-explorer-sidebar-auto-open-dismissed')).toBeNull();
  });

  describe('navigating away', () => {
    function renderRoutes() {
      return render(
        <Fragment>
          <Outlet />
          <SeerState />
        </Fragment>,
        {
          organization,
          additionalWrapper: SeerProviders,
          initialRouterConfig: {
            route: '/organizations/:orgId/',
            location: {pathname: `/organizations/${organization.slug}/dashboards/`},
            children: [
              // The app's route strings come from each route's `handle.path`.
              {
                path: 'dashboards/',
                handle: {path: 'dashboards/'},
                element: <AutoOpenPage />,
              },
              {path: 'monitors/', handle: {path: 'monitors/'}, element: <AutoOpenPage />},
              {path: 'issues/', handle: {path: 'issues/'}, element: null},
            ],
          },
        }
      );
    }

    it('closes an untouched auto-opened panel on a page without auto-open', async () => {
      const {router} = renderRoutes();
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));
      expect(
        await screen.findByRole('button', {name: 'seer closed'})
      ).toBeInTheDocument();

      // Not a dismissal: the next auto-open page opens it again.
      act(() => router.navigate(`/organizations/${organization.slug}/dashboards/`));
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    });

    it('keeps the panel open between auto-open pages', async () => {
      const {router} = renderRoutes();
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      act(() => router.navigate(`/organizations/${organization.slug}/monitors/`));
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));
      expect(
        await screen.findByRole('button', {name: 'seer closed'})
      ).toBeInTheDocument();
    });

    it('keeps the panel open once the user has used it', async () => {
      const {router} = renderRoutes();
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'use seer'}));
      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));

      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    });

    it('closes an untouched auto-opened panel after a reload', async () => {
      // The panel auto-opened on this page before the reload.
      sessionStorage.setItem('seer-explorer-sidebar-open', 'true');
      sessionStorage.setItem('seer-explorer-sidebar-untouched-auto-open', 'true');
      const {router} = renderRoutes();
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));

      expect(
        await screen.findByRole('button', {name: 'seer closed'})
      ).toBeInTheDocument();
    });

    it('keeps a panel the user opened before a reload', async () => {
      sessionStorage.setItem('seer-explorer-sidebar-open', 'true');
      const {router} = renderRoutes();
      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));

      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    });

    it('keeps a panel the user opened themselves', async () => {
      localStorage.setItem('seer-explorer-sidebar-auto-open-dismissed', 'true');
      const {router} = renderRoutes();

      await userEvent.click(await screen.findByRole('button', {name: 'seer closed'}));
      act(() => router.navigate(`/organizations/${organization.slug}/issues/`));

      expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    });
  });
});
