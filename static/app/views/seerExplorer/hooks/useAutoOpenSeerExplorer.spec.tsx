import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {GlobalDrawer} from '@sentry/scraps/drawer';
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

function AutoOpenPage() {
  useAutoOpenSeerExplorer();
  return null;
}

function SeerState() {
  const {isOpen, toggleSeerExplorer} = useSeerExplorerContext();
  return (
    <button type="button" onClick={toggleSeerExplorer}>
      {isOpen ? 'seer open' : 'seer closed'}
    </button>
  );
}

function renderPage({
  organization,
  showPage = true,
}: {
  organization: ReturnType<typeof OrganizationFixture>;
  showPage?: boolean;
}) {
  const tree = (page: boolean) => (
    <SeerExplorerSessionsProvider>
      <SeerExplorerChatStateProvider>
        <PictureInPictureProvider>
          <GlobalDrawer>
            <SeerExplorerContextProvider>
              {page ? <AutoOpenPage /> : null}
              <SeerState />
            </SeerExplorerContextProvider>
          </GlobalDrawer>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
  const result = render(tree(showPage), {organization});
  return {...result, setShowPage: (page: boolean) => result.rerender(tree(page))};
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
    renderPage({organization});

    expect(await screen.findByRole('button', {name: 'seer open'})).toBeInTheDocument();
  });

  it('does not open on a narrow viewport', async () => {
    mockViewportWidth(390);
    renderPage({organization});

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('does not open without the feature flag', async () => {
    renderPage({
      organization: OrganizationFixture({
        openMembership: true,
        hideAiFeatures: false,
        features: ['seer-explorer'],
      }),
    });

    expect(await screen.findByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('stays closed on later pages after the user closes it', async () => {
    const {setShowPage} = renderPage({organization});

    await userEvent.click(await screen.findByRole('button', {name: 'seer open'}));
    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();

    // Leave the page and come back: the dismissal outlives the page.
    setShowPage(false);
    setShowPage(true);

    expect(screen.getByRole('button', {name: 'seer closed'})).toBeInTheDocument();
  });

  it('clears the dismissal when the user opens the panel again', async () => {
    localStorage.setItem('seer-explorer-sidebar-auto-open-dismissed', 'true');
    renderPage({organization});

    await userEvent.click(await screen.findByRole('button', {name: 'seer closed'}));

    expect(screen.getByRole('button', {name: 'seer open'})).toBeInTheDocument();
    expect(localStorage.getItem('seer-explorer-sidebar-auto-open-dismissed')).toBeNull();
  });
});
