import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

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
  const {isOpen, hideSidebar, toggleSeerExplorer} = useSeerExplorerContext();
  return (
    <Fragment>
      <button type="button" onClick={toggleSeerExplorer}>
        {isOpen ? 'seer open' : 'seer closed'}
      </button>
      <button type="button" onClick={hideSidebar}>
        pop out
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
});
