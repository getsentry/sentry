import {Fragment, lazy, Suspense} from 'react';
import {Outlet} from 'react-router';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import {SEER_AUTO_OPEN_HANDLE} from './autoOpen';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatDispatch,
} from './seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from './seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from './seerExplorerSessionContext';
import {useSeerExplorerContext} from './useSeerExplorerContext';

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

function SeerState() {
  const {
    isOpen,
    hideSidebar,
    markSidebarMessageSent,
    setSidebarHasDraft,
    toggleSeerExplorer,
  } = useSeerExplorerContext();
  const dispatch = useSeerExplorerChatDispatch();
  return (
    <Fragment>
      <button type="button" onClick={toggleSeerExplorer}>
        {isOpen ? 'seer open' : 'seer closed'}
      </button>
      <button type="button" onClick={hideSidebar}>
        pop out
      </button>
      <button type="button" onClick={markSidebarMessageSent}>
        send message
      </button>
      <button type="button" onClick={() => dispatch({type: 'set run id', payload: 1})}>
        open session
      </button>
      <button type="button" onClick={() => dispatch({type: 'set run id', payload: null})}>
        new chat
      </button>
      <button type="button" onClick={() => setSidebarHasDraft(true)}>
        type draft
      </button>
    </Fragment>
  );
}

// A page whose code never finishes loading, like a lazy route chunk in flight.
const LoadingPage = lazy(() => new Promise<never>(() => {}));

describe('Seer Explorer auto-open', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: ['seer-explorer', 'seer-explorer-auto-open'],
  });

  function renderRoutes({org = organization}: {org?: typeof organization} = {}) {
    return render(
      <Fragment>
        <Outlet />
        <SeerState />
      </Fragment>,
      {
        organization: org,
        additionalWrapper: SeerProviders,
        initialRouterConfig: {
          route: '/organizations/:orgId/',
          location: {pathname: `/organizations/${org.slug}/dashboards/`},
          // The app's route strings come from each route's `handle.path`.
          children: [
            {
              path: 'dashboards/',
              handle: {path: 'dashboards/', ...SEER_AUTO_OPEN_HANDLE},
              element: null,
            },
            {
              path: 'monitors/',
              handle: {path: 'monitors/', ...SEER_AUTO_OPEN_HANDLE},
              element: (
                <Suspense fallback={null}>
                  <LoadingPage />
                </Suspense>
              ),
            },
            {path: 'issues/', handle: {path: 'issues/'}, element: null},
          ],
        },
      }
    );
  }

  function navigate(router: ReturnType<typeof renderRoutes>['router'], page: string) {
    act(() => router.navigate(`/organizations/${organization.slug}/${page}/`));
  }

  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    mockViewportWidth(1440);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/runs/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/explorer-chat/1/`,
      body: {session: null},
    });
  });

  it('opens the sidebar on a wide viewport', async () => {
    renderRoutes();

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('does not open on a narrow viewport', async () => {
    mockViewportWidth(390);
    renderRoutes();

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('does not open without the feature flag', async () => {
    renderRoutes({
      org: OrganizationFixture({
        openMembership: true,
        hideAiFeatures: false,
        features: ['seer-explorer'],
      }),
    });

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('stays closed on later pages after the user closes it', async () => {
    const {router} = renderRoutes();

    await userEvent.click(await screen.findByRole('button', {name: 'seer open'}));
    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    // Leave the page and come back: the dismissal outlives the page.
    navigate(router, 'issues');
    navigate(router, 'dashboards');

    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('does not count popping the panel out as a dismissal', async () => {
    const {router} = renderRoutes();

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'pop out'}));
    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    navigate(router, 'issues');
    navigate(router, 'dashboards');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('clears the dismissal when the user opens the panel again', async () => {
    localStorage.setItem('seer-explorer-sidebar-auto-open-dismissed', 'true');
    renderRoutes();

    await userEvent.click(await screen.findByRole('button', {name: 'seer closed'}));

    expect(screen.getByRole('button', {name: 'seer open'})).toBeInTheDocument();
    expect(localStorage.getItem('seer-explorer-sidebar-auto-open-dismissed')).toBeNull();
  });

  it('closes an untouched auto-opened panel on a page without auto-open', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    navigate(router, 'issues');
    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    // Not a dismissal: the next auto-open page opens it again.
    navigate(router, 'dashboards');
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps the panel open on an auto-open page that is still loading', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    navigate(router, 'monitors');
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    navigate(router, 'issues');
    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('keeps the panel open once the user has sent a message, before Seer answers', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    // The first message has no run id until Seer responds.
    await userEvent.click(screen.getByRole('button', {name: 'send message'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps the panel open once the user has opened a session', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'open session'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps the panel open after the user clears their session', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'send message'}));
    await userEvent.click(screen.getByRole('button', {name: 'open session'}));
    await userEvent.click(screen.getByRole('button', {name: 'new chat'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps the panel open after the user continues a restored chat and clears it', async () => {
    // A reload restored this tab's chat; the panel auto-opens on top of it.
    sessionStorage.setItem('seer-explorer-run-id', '1');
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    // Continuing the chat keeps its run id, then a new chat clears it.
    await userEvent.click(screen.getByRole('button', {name: 'send message'}));
    await userEvent.click(screen.getByRole('button', {name: 'new chat'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps the panel open while the composer holds a draft', async () => {
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'type draft'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('closes an untouched auto-opened panel after a reload', async () => {
    // The panel auto-opened on this page before the reload.
    sessionStorage.setItem('seer-explorer-sidebar-open', 'true');
    sessionStorage.setItem('seer-explorer-sidebar-untouched-auto-open', 'true');
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('keeps a panel the user opened before a reload', async () => {
    sessionStorage.setItem('seer-explorer-sidebar-open', 'true');
    const {router} = renderRoutes();
    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();

    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('keeps a panel the user opened themselves', async () => {
    localStorage.setItem('seer-explorer-sidebar-auto-open-dismissed', 'true');
    const {router} = renderRoutes();

    await userEvent.click(await screen.findByRole('button', {name: 'seer closed'}));
    navigate(router, 'issues');

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });
});
