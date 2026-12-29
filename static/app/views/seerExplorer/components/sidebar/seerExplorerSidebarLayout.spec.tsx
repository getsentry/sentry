import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';
import * as drawerModule from '@sentry/scraps/drawer';
import {GlobalDrawer, useDrawer} from '@sentry/scraps/drawer';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import * as analytics from 'sentry/utils/analytics';
import {sessionStorageWrapper} from 'sentry/utils/sessionStorage';
import * as useDimensionsModule from 'sentry/utils/useDimensions';
import type {OpenSeerExplorerDrawerOptions} from 'sentry/views/seerExplorer/components/drawer/useSeerExplorerDrawer';
import * as useSeerExplorerModule from 'sentry/views/seerExplorer/hooks/useSeerExplorer';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatState,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from 'sentry/views/seerExplorer/seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';
import {useSeerExplorerContext} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {SeerExplorerSidebarLayout} from './seerExplorerSidebarLayout';

const POSITION_KEY = 'seer-explorer-sidebar-position';

const seerFeatures = ['seer-explorer'];

const defaultHookReturn: ReturnType<typeof useSeerExplorerModule.useSeerExplorer> = {
  sessionData: null,
  hasLoadedSession: true,
  featureId: null,
  billingFeature: 1,
  ownerOnly: true,
  isBusy: false,
  isError: false,
  hasSessionLoadError: false,
  errorStatusCode: undefined,
  isTimedOut: false,
  runId: null,
  hasSentInterrupt: false,
  sendMessage: jest.fn(),
  requestError: null,
  switchToRun: jest.fn(),
  startNewSession: jest.fn(),
  interruptRun: jest.fn(),
  respondToUserInput: jest.fn(),
  chatModelSelection: null,
};

// Non-zero size so the SplitPanel isn't gated out (jsdom reports 0×0). Wide
// enough to fit the app and Seer side by side, so `auto` docks right.
const CONTAINER_SIZE = {width: 1200, height: 800};
// Too narrow for the app and Seer minimums side by side, so `auto` docks bottom.
const NARROW_CONTAINER_SIZE = {width: 700, height: 800};
// Narrower than the app's minimum width, like a phone in portrait.
const PHONE_CONTAINER_SIZE = {width: 393, height: 615};
// Wider than the app's minimum, but too narrow for both panes and too short to
// stack them, like a folded phone in landscape.
const SMALL_LANDSCAPE_CONTAINER_SIZE = {width: 590, height: 400};

function mockContainerSize(size: {height: number; width: number}) {
  return jest
    .spyOn(useDimensionsModule, 'useDimensions')
    .mockReturnValue({ref: jest.fn(), ...size});
}

// Drive matchMedia per-query so the short-landscape check can be toggled.
function mockMatchMedia(matches: (query: string) => boolean) {
  window.matchMedia = jest
    .fn()
    .mockImplementation((query: string) => ({
      matches: matches(query),
      media: query,
      onchange: null,
      addListener: jest.fn(),
      removeListener: jest.fn(),
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      dispatchEvent: jest.fn(),
    }));
}

// Orientation is driven by the measured split container width, so a "wide
// screen" is a container that fits both panes.
function mockWideScreen(wide: boolean) {
  mockContainerSize(wide ? CONTAINER_SIZE : NARROW_CONTAINER_SIZE);
}

function OpenSeerControl({options}: {options?: OpenSeerExplorerDrawerOptions}) {
  const {openSeerExplorer, toggleSeerExplorer} = useSeerExplorerContext();
  const {openDrawer} = useDrawer();
  return (
    <Fragment>
      <button type="button" onClick={() => openSeerExplorer(options)}>
        open-seer
      </button>
      <button type="button" onClick={() => toggleSeerExplorer()}>
        toggle-seer
      </button>
      <Button
        onClick={() =>
          openDrawer(() => <div>drawer content</div>, {
            ariaLabel: 'Test drawer',
            mode: 'passive',
          })
        }
      >
        open-drawer
      </Button>
    </Fragment>
  );
}

function sidebarTree(openOptions?: OpenSeerExplorerDrawerOptions) {
  return (
    <SeerExplorerSessionsProvider>
      <SeerExplorerChatStateProvider>
        <PictureInPictureProvider>
          <GlobalDrawer>
            <SeerExplorerContextProvider>
              <SeerExplorerSidebarLayout>
                <div>main app content</div>
              </SeerExplorerSidebarLayout>
              <OpenSeerControl options={openOptions} />
            </SeerExplorerContextProvider>
          </GlobalDrawer>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
}

function renderSidebar(
  organization: ReturnType<typeof OrganizationFixture>,
  openOptions?: OpenSeerExplorerDrawerOptions,
  query?: Record<string, string>
) {
  return render(sidebarTree(openOptions), {
    organization,
    ...(query ? {initialRouterConfig: {location: {pathname: '/issues/', query}}} : {}),
  });
}

// The split divider is a `role="separator"`; its `data-orientation` is the
// layout orientation (`horizontal` = right dock, `vertical` = bottom dock).
// Absent when there's no split (Seer closed / not yet measured).
function splitOrientation() {
  return screen.queryByRole('separator')?.getAttribute('data-orientation') ?? undefined;
}

describe('SeerExplorerSidebarLayout', () => {
  const orgWithSidebar = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: seerFeatures,
  });

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    localStorage.clear();
    jest.clearAllMocks();
    // Narrow container by default → auto docks to the bottom.
    mockWideScreen(false);
    mockMatchMedia(() => false);
    jest
      .spyOn(useSeerExplorerModule, 'useSeerExplorer')
      .mockReturnValue(defaultHookReturn);
    MockApiClient.addMockResponse({
      url: `/organizations/${orgWithSidebar.slug}/seer/runs/`,
      method: 'GET',
      body: [],
    });
    // Slack integration lookup that drives the reinstall nudge.
    MockApiClient.addMockResponse({
      url: `/organizations/${orgWithSidebar.slug}/integrations/`,
      method: 'GET',
      body: [],
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
    delete (window as {documentPictureInPicture?: unknown}).documentPictureInPicture;
  });

  it('renders content untouched (no split panel) when Seer Explorer is disabled', async () => {
    const orgWithoutExplorer = OrganizationFixture({
      openMembership: true,
      hideAiFeatures: false,
      features: [],
    });

    renderSidebar(orgWithoutExplorer);

    expect(await screen.findByText('main app content')).toBeInTheDocument();
    expect(splitOrientation()).toBeUndefined();
    expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
  });

  it('keeps content full-width until Seer is opened', async () => {
    renderSidebar(orgWithSidebar);

    expect(await screen.findByText('main app content')).toBeInTheDocument();
    // Closed → no split divider, no Seer content.
    expect(splitOrientation()).toBeUndefined();
    expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
  });

  it('renders the app content before the container is measured', async () => {
    // jsdom reports 0×0 until measured; the routed app must still be in the tree.
    jest
      .spyOn(useDimensionsModule, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 0, height: 0});

    renderSidebar(orgWithSidebar);

    expect(await screen.findByText('main app content')).toBeInTheDocument();
    // No split until measured.
    expect(splitOrientation()).toBeUndefined();
  });

  it('does not remount the app when the container is measured', async () => {
    // Start unmeasured, then report a real size — the routed app DOM node must
    // be preserved (the SplitPanel is always rendered, never swapped in).
    const dims = jest
      .spyOn(useDimensionsModule, 'useDimensions')
      .mockReturnValue({ref: jest.fn(), width: 0, height: 0});

    const {rerender} = render(sidebarTree(), {organization: orgWithSidebar});
    const before = await screen.findByText('main app content');

    dims.mockReturnValue({ref: jest.fn(), ...CONTAINER_SIZE});
    rerender(sidebarTree());

    expect(screen.getByText('main app content')).toBe(before);
  });

  it('docks Seer to the bottom on a narrow viewport (auto)', async () => {
    mockWideScreen(false);
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('vertical');
  });

  it('docks Seer to the right on a wide viewport (auto)', async () => {
    mockWideScreen(true);
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('horizontal');
  });

  it('docks Seer to the right once both panes fit side by side (auto)', async () => {
    // 480px app minimum + 320px Seer minimum.
    mockContainerSize({width: 800, height: 800});
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('horizontal');
  });

  it('docks Seer to the bottom when the panes would not fit side by side (auto)', async () => {
    mockContainerSize({width: 799, height: 800});
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('vertical');
  });

  it('docks Seer to the right on a short landscape viewport that fits both panes (auto)', async () => {
    mockMatchMedia(query => query.includes('orientation: landscape'));
    mockContainerSize({width: 750, height: 400});
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('horizontal');
  });

  it.each(['auto', 'right', 'bottom'])(
    'opens Seer over the whole pane on a short landscape viewport that cannot fit both panes (%s)',
    async position => {
      localStorage.setItem(POSITION_KEY, JSON.stringify(position));
      mockMatchMedia(query => query.includes('orientation: landscape'));
      mockContainerSize(SMALL_LANDSCAPE_CONTAINER_SIZE);

      renderSidebar(orgWithSidebar);
      await userEvent.click(screen.getByText('open-seer'));

      expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
      expect(splitOrientation()).toBe('vertical');
      expect(Number(screen.getByRole('separator').getAttribute('aria-valuenow'))).toBe(0);
    }
  );

  it('lets a persisted position override the viewport default', async () => {
    // Force "right" even on a narrow viewport (auto would be bottom).
    localStorage.setItem(POSITION_KEY, JSON.stringify('right'));
    mockWideScreen(false);

    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('horizontal');
  });

  it('docks Seer to the bottom on a phone-width viewport even when right is persisted', async () => {
    // Narrower than the app's 480px minimum: a right dock would push Seer off-screen.
    localStorage.setItem(POSITION_KEY, JSON.stringify('right'));
    mockContainerSize(PHONE_CONTAINER_SIZE);

    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('vertical');
  });

  it('opens Seer over the whole pane on a phone-width viewport', async () => {
    mockContainerSize(PHONE_CONTAINER_SIZE);

    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

    // The divider's value is the app pane's size.
    expect(Number(screen.getByRole('separator').getAttribute('aria-valuenow'))).toBe(0);
  });

  it('does not persist Seer size from a resize on a phone-width viewport', async () => {
    mockContainerSize(PHONE_CONTAINER_SIZE);
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    const input = await screen.findByTestId('seer-explorer-input');
    await waitFor(() => expect(input).toHaveFocus());

    const separator = screen.getByRole('separator');
    separator.focus();
    await userEvent.keyboard('{ArrowDown}');

    // The drag lands (the app pane grows), but the size saved for wider
    // screens is left alone.
    await waitFor(() => expect(Number(separator.getAttribute('aria-valuenow'))).toBe(10));
    expect(localStorage.getItem('seer-explorer-sidebar-seer-size:bottom')).toBeNull();
  });

  it('changes and persists the dock position via Seer settings', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    mockWideScreen(false); // auto → bottom
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    const input = await screen.findByTestId('seer-explorer-input');
    expect(splitOrientation()).toBe('vertical');

    // The content auto-focuses the textarea ~100ms after opening. Wait for that
    // to settle first — otherwise it can steal focus from (and close) the dock
    // menu mid-interaction, dropping the selection.
    await waitFor(() => expect(input).toHaveFocus());

    await userEvent.click(screen.getByRole('button', {name: 'Seer settings'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Right'}));

    await waitFor(() => expect(splitOrientation()).toBe('horizontal'));
    await waitFor(() =>
      expect(localStorage.getItem(POSITION_KEY)).toBe(JSON.stringify('right'))
    );
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'seer.explorer.sidebar.position_changed',
      expect.objectContaining({
        position: 'right',
        browser_width: expect.any(Number),
        browser_height: expect.any(Number),
      })
    );
  });

  it('persists Seer size from a divider resize', async () => {
    // Right dock, available width 1200, default Seer 420 → content seeds to 780.
    // Growing the content pane by one keyboard step (ArrowRight, +10 → 790)
    // shrinks Seer to 1200 − 790 = 410, which is what we persist.
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    mockWideScreen(true);
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    const input = await screen.findByTestId('seer-explorer-input');

    // The content auto-focuses the textarea ~100ms after opening; let it settle
    // before moving focus to the divider so the keypress lands on the separator.
    await waitFor(() => expect(input).toHaveFocus());

    const separator = screen.getByRole('separator');
    separator.focus();
    await userEvent.keyboard('{ArrowRight}');

    await waitFor(() =>
      expect(localStorage.getItem('seer-explorer-sidebar-seer-size:right')).toBe('410')
    );
    expect(trackAnalyticsSpy).toHaveBeenCalledWith(
      'seer.explorer.sidebar.resized',
      expect.objectContaining({
        orientation: 'right',
        // Exact persisted size is 410; analytics buckets to nearest 50px.
        seer_size: 400,
        seer_size_percent: 34,
        browser_width: expect.any(Number),
        browser_height: expect.any(Number),
      })
    );
  });

  it('does not persist Seer size on open (only on a real resize)', async () => {
    // Persistence runs through `onResizeEnd`, which fires only on a committed
    // drag/keyboard/double-click — never on open or the measure-driven seed. So
    // nothing is written on open; reads fall back to the default size.
    mockWideScreen(true);
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

    expect(localStorage.getItem('seer-explorer-sidebar-seer-size:right')).toBeNull();
  });

  it('does not clobber a saved Seer size that no longer fits the viewport', async () => {
    // Bottom dock, viewport too short to fit the saved Seer size (700) alongside
    // the content minimum. Opening must not write anything (no committed resize),
    // so the saved preference survives and is restored once the viewport has room.
    mockContainerSize({width: NARROW_CONTAINER_SIZE.width, height: 360}); // auto → bottom
    localStorage.setItem('seer-explorer-sidebar-seer-size:bottom', '700');

    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

    expect(localStorage.getItem('seer-explorer-sidebar-seer-size:bottom')).toBe('700');
  });

  it('switches to the run when opened with a runId (deep link / session picker)', async () => {
    mockWideScreen(true);
    MockApiClient.addMockResponse({
      url: `/organizations/${orgWithSidebar.slug}/seer/explorer-chat/99/`,
      method: 'GET',
      body: {session: {blocks: []}},
    });
    renderSidebar(orgWithSidebar, {runId: 99});

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    await waitFor(() =>
      expect(sessionStorageWrapper.getItem('seer-explorer-run-id')).toBe('99')
    );
  });

  it('auto-submits an initialQuery when opened (command palette)', async () => {
    mockWideScreen(true);
    renderSidebar(orgWithSidebar, {
      initialQuery: 'find the bug',
      initialQueryReferrer: 'command_palette.tab',
    });

    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    await waitFor(() =>
      expect(defaultHookReturn.sendMessage).toHaveBeenCalledWith(
        'find the bug',
        undefined,
        undefined,
        undefined,
        'command_palette.tab'
      )
    );
  });

  it('does not resubmit a command-palette query after close and reopen', async () => {
    mockWideScreen(true);
    renderSidebar(orgWithSidebar, {
      initialQuery: 'find the bug',
      initialQueryReferrer: 'command_palette.tab',
    });

    // First open auto-submits the forwarded query exactly once.
    await userEvent.click(screen.getByText('open-seer'));
    await screen.findByTestId('seer-explorer-input');
    await waitFor(() => expect(defaultHookReturn.sendMessage).toHaveBeenCalledTimes(1));

    // Close, then reopen via toggle (which forwards no query). The content
    // remounts with a fresh submit guard, so a lingering query would resubmit.
    await userEvent.click(screen.getByText('toggle-seer'));
    await waitFor(() =>
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument()
    );
    await userEvent.click(screen.getByText('toggle-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

    expect(defaultHookReturn.sendMessage).toHaveBeenCalledTimes(1);
  });

  it('re-submits the same query when re-forwarded while open', async () => {
    mockWideScreen(true);
    renderSidebar(orgWithSidebar, {
      initialQuery: 'find the bug',
      initialQueryReferrer: 'command_palette.tab',
    });

    // First forward auto-submits once.
    await userEvent.click(screen.getByText('open-seer'));
    await screen.findByTestId('seer-explorer-input');
    await waitFor(() => expect(defaultHookReturn.sendMessage).toHaveBeenCalledTimes(1));

    // Forwarding the same query again (palette) starts a fresh session and must
    // submit again, even though the sidebar content stays mounted.
    await userEvent.click(screen.getByText('open-seer'));
    await waitFor(() => expect(defaultHookReturn.sendMessage).toHaveBeenCalledTimes(2));
  });

  it('tracks the global-panel-opened analytics when the sidebar opens', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    mockWideScreen(true);
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));
    await screen.findByTestId('seer-explorer-input');

    await waitFor(() =>
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'seer.explorer.global_panel.opened',
        expect.objectContaining({isDrawer: false})
      )
    );
  });

  it('tracks picture-in-picture open analytics when selecting Windowed', async () => {
    const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
    const requestWindow = jest
      .fn()
      .mockResolvedValue({
        document: document.implementation.createHTMLDocument('pip'),
        close: jest.fn(),
        focus: jest.fn(),
        addEventListener: jest.fn(),
        removeEventListener: jest.fn(),
        closed: false,
      });
    Object.defineProperty(window, 'documentPictureInPicture', {
      configurable: true,
      writable: true,
      value: {requestWindow, window: null},
    });

    mockWideScreen(true);
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    const input = await screen.findByTestId('seer-explorer-input');
    await waitFor(() => expect(input).toHaveFocus());

    await userEvent.click(screen.getByRole('button', {name: 'Seer settings'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Windowed'}));

    await waitFor(() => expect(requestWindow).toHaveBeenCalled());
    await waitFor(() =>
      expect(trackAnalyticsSpy).toHaveBeenCalledWith(
        'seer.explorer.sidebar.position_changed',
        expect.objectContaining({
          position: 'pip',
          browser_width: expect.any(Number),
          browser_height: expect.any(Number),
        })
      )
    );
  });

  it('keeps the app rendered when the Seer panel throws', async () => {
    // Seer renders as a sibling of the routed app in the split panel, so
    // without a boundary of its own a throw in the chat unmounts the page the
    // user was on. Anything the panel reads off a session can throw — the
    // containment is what keeps that from being a page-wide crash.
    const errorSpy = jest.spyOn(console, 'error').mockImplementation(() => {});
    mockWideScreen(true);
    jest.spyOn(useSeerExplorerModule, 'useSeerExplorer').mockImplementation(() => {
      throw new TypeError("Cannot read properties of undefined (reading 'map')");
    });

    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));

    expect(await screen.findByText('There was a problem with Seer.')).toBeInTheDocument();
    expect(screen.getByText('main app content')).toBeInTheDocument();

    errorSpy.mockRestore();
  });

  it('closes the sidebar from the close button', async () => {
    mockWideScreen(true);
    renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));

    await waitFor(() =>
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument()
    );
    expect(splitOrientation()).toBeUndefined();
  });

  it('keeps the sidebar open across a reload', async () => {
    mockWideScreen(true);
    const {unmount} = renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    unmount();

    renderSidebar(orgWithSidebar);

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('horizontal');
  });

  it('keeps the sidebar closed across a reload after closing it', async () => {
    mockWideScreen(true);
    const {unmount} = renderSidebar(orgWithSidebar);
    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));
    await waitFor(() =>
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument()
    );
    unmount();

    renderSidebar(orgWithSidebar);

    expect(await screen.findByText('main app content')).toBeInTheDocument();
    expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
    expect(splitOrientation()).toBeUndefined();
  });

  it('has drawers cover Seer while it is docked right', async () => {
    mockWideScreen(true);
    const drawerPlacement = jest.spyOn(drawerModule, 'useDrawerPlacement');
    renderSidebar(orgWithSidebar);
    expect(drawerPlacement).toHaveBeenLastCalledWith({minWidth: 0, topOffset: 0});

    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    // The default 420px Seer width, measured from the container's right edge.
    expect(drawerPlacement).toHaveBeenLastCalledWith({minWidth: 420, topOffset: 0});
    expect(screen.getByRole('separator')).not.toHaveAttribute('inert');

    await userEvent.click(screen.getByText('open-drawer'));
    expect(
      await screen.findByRole('complementary', {name: 'Test drawer'})
    ).toBeInTheDocument();
    // The divider's hit area extends past the drawer's edge, so it stops resizing.
    expect(screen.getByRole('separator', {hidden: true})).toHaveAttribute('inert');

    await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));
    await waitFor(() =>
      expect(drawerPlacement).toHaveBeenLastCalledWith({minWidth: 0, topOffset: 0})
    );
  });

  it('does not have drawers cover Seer while it is docked to the bottom', async () => {
    const drawerPlacement = jest.spyOn(drawerModule, 'useDrawerPlacement');
    renderSidebar(orgWithSidebar);

    await userEvent.click(screen.getByText('open-seer'));
    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    expect(splitOrientation()).toBe('vertical');
    expect(drawerPlacement).toHaveBeenLastCalledWith({minWidth: 0, topOffset: 0});

    await userEvent.click(screen.getByText('open-drawer'));
    expect(
      await screen.findByRole('complementary', {name: 'Test drawer'})
    ).toBeInTheDocument();
    expect(screen.getByRole('separator')).not.toHaveAttribute('inert');
  });

  describe('explorerRunId param', () => {
    beforeEach(() => {
      MockApiClient.addMockResponse({
        url: `/organizations/${orgWithSidebar.slug}/seer/explorer-chat/99/`,
        method: 'GET',
        body: {session: {blocks: []}},
      });
    });

    it('opens from the param and removes it on close', async () => {
      mockWideScreen(true);
      const {router} = renderSidebar(orgWithSidebar, undefined, {
        explorerRunId: '99',
        query: 'is:unresolved',
      });

      expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
      expect(router.location.query.explorerRunId).toBe('99');

      await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));

      await waitFor(() => expect(router.location.query.explorerRunId).toBeUndefined());
      expect(router.location.query.query).toBe('is:unresolved');
      // Dropping the param must not look like a new link and reopen Seer.
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
    });

    it('keeps the closed and open states in browser history', async () => {
      mockWideScreen(true);
      const {router} = renderSidebar(orgWithSidebar, undefined, {explorerRunId: '99'});
      expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));
      await waitFor(() => expect(router.location.query.explorerRunId).toBeUndefined());

      act(() => router.navigate('/issues/?query=is%3Aresolved'));
      await waitFor(() => expect(router.location.query.query).toBe('is:resolved'));

      // Back lands on the page as it was after closing: no param, Seer closed.
      act(() => router.navigate(-1));
      await waitFor(() => expect(router.location.query.query).toBeUndefined());
      expect(router.location.query.explorerRunId).toBeUndefined();
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();

      // Back again returns to the link, which reopens the chat.
      act(() => router.navigate(-1));
      await waitFor(() => expect(router.location.query.explorerRunId).toBe('99'));
      expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    });

    it('keeps the param when redocking from the popped-out window', async () => {
      let firePagehide = () => {};
      const pip = {
        document: document.implementation.createHTMLDocument('pip'),
        close: jest.fn(),
        focus: jest.fn(),
        addEventListener: jest.fn((event: string, handler: () => void) => {
          if (event === 'pagehide') {
            firePagehide = handler;
          }
        }),
        removeEventListener: jest.fn(),
        closed: false,
      };
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {requestWindow: jest.fn().mockResolvedValue(pip), window: null},
      });

      mockWideScreen(true);
      const {router} = renderSidebar(orgWithSidebar, undefined, {explorerRunId: '99'});
      const input = await screen.findByTestId('seer-explorer-input');
      // Opening focuses the input; wait for it so the focus move can't close the menu below.
      await waitFor(() => expect(input).toHaveFocus());

      await userEvent.click(screen.getByRole('button', {name: 'Seer settings'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Windowed'}));
      await waitFor(() => expect(splitOrientation()).toBeUndefined());
      expect(router.location.query.explorerRunId).toBe('99');

      // Closing the window natively redocks Seer instead of closing it.
      act(() => firePagehide());

      expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
      expect(router.location.query.explorerRunId).toBe('99');
    });
  });

  describe('explorerPrompt param', () => {
    beforeEach(() => {
      // Let the chat content see the run the link replaces.
      jest
        .spyOn(useSeerExplorerModule, 'useSeerExplorer')
        .mockImplementation(() => ({
          ...defaultHookReturn,
          runId: useSeerExplorerChatState().runId,
        }));
      MockApiClient.addMockResponse({
        url: `/organizations/${orgWithSidebar.slug}/seer/explorer-chat/99/`,
        method: 'GET',
        body: {session: {blocks: []}},
      });
    });

    it('opens a new chat with the prompt in the composer, unsent', async () => {
      const trackAnalytics = jest.spyOn(analytics, 'trackAnalytics');
      const {router} = renderSidebar(orgWithSidebar, undefined, {
        explorerPrompt: 'Why is checkout\u202E slow?',
        query: 'is:unresolved',
      });

      expect(await screen.findByTestId('seer-explorer-input')).toHaveTextContent(
        'Why is checkout slow?'
      );
      expect(defaultHookReturn.sendMessage).not.toHaveBeenCalled();
      expect(screen.getByTestId('seer-explorer-link-prompt-notice')).toHaveTextContent(
        'This prompt came from the internet. Like all things, make sure it says what you want it to do.'
      );
      await waitFor(() => expect(router.location.query.explorerPrompt).toBeUndefined());
      expect(router.location.query.query).toBe('is:unresolved');
      expect(
        trackAnalytics.mock.calls.filter(
          ([event]) => event === 'seer.explorer.prompt_deep_link.opened'
        )
      ).toEqual([
        [
          'seer.explorer.prompt_deep_link.opened',
          expect.objectContaining({prompt_length: 21}),
        ],
      ]);
    });

    it('warns about the prompt until it is cleared', async () => {
      renderSidebar(orgWithSidebar, undefined, {explorerPrompt: 'Link prompt'});
      expect(
        await screen.findByTestId('seer-explorer-link-prompt-notice')
      ).toBeInTheDocument();

      const editor = screen.getByRole('combobox', {name: 'Ask Seer a question'});
      // user-event does not yet recognize contenteditable="plaintext-only".
      editor.setAttribute('contenteditable', 'true');
      await userEvent.clear(editor);

      await waitFor(() =>
        expect(
          screen.queryByTestId('seer-explorer-link-prompt-notice')
        ).not.toBeInTheDocument()
      );
      await userEvent.type(editor, 'My own question');
      expect(
        screen.queryByTestId('seer-explorer-link-prompt-notice')
      ).not.toBeInTheDocument();
    });

    it('stops warning once Seer is closed with the prompt unsent', async () => {
      mockWideScreen(true);
      renderSidebar(orgWithSidebar, undefined, {explorerPrompt: 'Link prompt'});
      expect(
        await screen.findByTestId('seer-explorer-link-prompt-notice')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Close Seer'}));
      await waitFor(() =>
        expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument()
      );
      await userEvent.click(screen.getByText('open-seer'));
      const editor = await screen.findByRole('combobox', {name: 'Ask Seer a question'});
      // user-event does not yet recognize contenteditable="plaintext-only".
      editor.setAttribute('contenteditable', 'true');
      await userEvent.type(editor, 'My own question');

      expect(
        screen.queryByTestId('seer-explorer-link-prompt-notice')
      ).not.toBeInTheDocument();
    });

    it('stops warning once the chat moves to another window', async () => {
      let firePagehide = () => {};
      const pip = {
        document: document.implementation.createHTMLDocument('pip'),
        close: jest.fn(),
        focus: jest.fn(),
        addEventListener: jest.fn((event: string, handler: () => void) => {
          if (event === 'pagehide') {
            firePagehide = handler;
          }
        }),
        removeEventListener: jest.fn(),
        closed: false,
      };
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {requestWindow: jest.fn().mockResolvedValue(pip), window: null},
      });

      mockWideScreen(true);
      renderSidebar(orgWithSidebar, undefined, {explorerPrompt: 'Link prompt'});
      expect(
        await screen.findByTestId('seer-explorer-link-prompt-notice')
      ).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Seer settings'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Windowed'}));
      await waitFor(() => expect(splitOrientation()).toBeUndefined());
      act(() => firePagehide());

      const editor = await screen.findByRole('combobox', {name: 'Ask Seer a question'});
      // user-event does not yet recognize contenteditable="plaintext-only".
      editor.setAttribute('contenteditable', 'true');
      await userEvent.type(editor, 'My own question');
      expect(
        screen.queryByTestId('seer-explorer-link-prompt-notice')
      ).not.toBeInTheDocument();
    });

    it('replaces the open chat and keeps its draft', async () => {
      sessionStorageWrapper.setItem('seer-explorer-run-id', JSON.stringify(99));
      sessionStorageWrapper.setItem(
        'seer-explorer-draft:99',
        JSON.stringify({text: 'Draft for run 99', mentions: []})
      );
      const {router} = renderSidebar(orgWithSidebar);
      await userEvent.click(screen.getByText('open-seer'));
      expect(await screen.findByTestId('seer-explorer-input')).toHaveTextContent(
        'Draft for run 99'
      );

      act(() => router.navigate('/issues/?explorerPrompt=Link%20prompt'));

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent(
          /^Link prompt$/
        )
      );
      expect(sessionStorageWrapper.getItem('seer-explorer-run-id')).toBeNull();
      expect(sessionStorageWrapper.getItem('seer-explorer-draft:99')).toContain(
        'Draft for run 99'
      );
    });

    it('drops a pending Ask Seer question', async () => {
      const {router} = renderSidebar(orgWithSidebar, {
        chatPrompt: {text: 'What caused this spike?'},
      });
      await userEvent.click(screen.getByText('open-seer'));
      expect(await screen.findByText('What caused this spike?')).toBeInTheDocument();

      act(() => router.navigate('/issues/?explorerPrompt=Link%20prompt'));

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent('Link prompt')
      );
      expect(screen.queryByText('What caused this spike?')).not.toBeInTheDocument();
    });

    it('puts the prompt above what the user typed in a new chat', async () => {
      const {router} = renderSidebar(orgWithSidebar);
      await userEvent.click(screen.getByText('open-seer'));
      const editor = await screen.findByRole('combobox', {name: 'Ask Seer a question'});
      // user-event does not yet recognize contenteditable="plaintext-only".
      editor.setAttribute('contenteditable', 'true');
      await userEvent.type(editor, 'My own question');

      act(() => router.navigate('/issues/?explorerPrompt=Link%20prompt'));

      await waitFor(() =>
        expect(screen.getByTestId('seer-explorer-input')).toHaveTextContent(
          'Link prompt My own question'
        )
      );
    });

    it('removes a run link sent with the prompt', async () => {
      const {router} = renderSidebar(orgWithSidebar, undefined, {
        explorerRunId: '99',
        explorerPrompt: 'Link prompt',
      });

      expect(await screen.findByTestId('seer-explorer-input')).toHaveTextContent(
        'Link prompt'
      );
      await waitFor(() => expect(router.location.query.explorerPrompt).toBeUndefined());
      expect(router.location.query.explorerRunId).toBeUndefined();
      expect(sessionStorageWrapper.getItem('seer-explorer-run-id')).toBeNull();
    });

    it('only removes an unusable prompt', async () => {
      const {router} = renderSidebar(orgWithSidebar, undefined, {
        explorerPrompt: '/investigate',
      });

      await waitFor(() => expect(router.location.query.explorerPrompt).toBeUndefined());
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
    });

    it('only removes the prompt when Seer Explorer is disabled', async () => {
      const orgWithoutExplorer = OrganizationFixture({
        openMembership: true,
        hideAiFeatures: false,
        features: [],
      });
      const {router} = renderSidebar(orgWithoutExplorer, undefined, {
        explorerPrompt: 'Why is checkout slow?',
      });

      await waitFor(() => expect(router.location.query.explorerPrompt).toBeUndefined());
      expect(screen.queryByTestId('seer-explorer-input')).not.toBeInTheDocument();
    });
  });
});
