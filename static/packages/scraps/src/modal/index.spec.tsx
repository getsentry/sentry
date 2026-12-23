import type * as React from 'react';
import {Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {HotkeyManager} from '@tanstack/react-hotkeys';
import {
  act,
  render,
  renderHook,
  screen,
  waitFor,
  waitForElementToBeRemoved,
  within,
} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {AlwaysAvailableHotkeys, useHotkeys} from '@sentry/scraps/hotkey';
import {InfoText} from '@sentry/scraps/info';
import {GlobalModal, openModal, closeModal, useModal} from '@sentry/scraps/modal';
import {OverlayContextProvider} from '@sentry/scraps/overlayContext';
import {lightTheme} from '@sentry/scraps/theme';

import {addBrowserExtensionNode} from '../../test/browserExtension';

function wrapper({children}: React.PropsWithChildren) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

beforeAll(() => {
  jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
});

afterEach(() => {
  closeModal();
});

afterAll(() => {
  jest.restoreAllMocks();
});

it('renders a request opened before the host mounts', () => {
  openModal(({Body}) => <Body>Already open</Body>);
  render(<GlobalModal />, {wrapper});
  expect(screen.getByRole('dialog')).toHaveTextContent('Already open');
});

it('hides the standalone background and restores it on unmount', () => {
  const background = document.createElement('main');
  background.setAttribute('aria-hidden', 'false');
  document.body.appendChild(background);
  const {unmount} = render(<GlobalModal />, {wrapper});
  try {
    act(() => openModal(({Body}) => <Body>Accessible dialog</Body>));
    expect(background).toHaveAttribute('aria-hidden', 'true');
    // oxlint-disable-next-line testing-library/no-node-access -- Check the portal's accessibility and container styles.
    const portal = screen.getByRole('dialog').closest('[data-overlay="modal"]');
    expect(portal).not.toHaveAttribute('aria-hidden', 'true');
    expect(portal).toHaveStyle({containerType: 'inline-size'});
    unmount();
    expect(background).not.toHaveAttribute('aria-hidden', 'true');
  } finally {
    background.remove();
  }
});

it('makes the background accessible again after closing', async () => {
  const root = document.createElement('main');
  root.setAttribute('aria-hidden', 'false');
  document.body.appendChild(root);
  render(<GlobalModal />, {wrapper});
  try {
    act(() => openModal(({Header}) => <Header title="Root integration" />));
    expect(root).toHaveAttribute('aria-hidden', 'true');
    await userEvent.click(screen.getByRole('button', {name: 'Close Modal'}));
    expect(root).not.toHaveAttribute('aria-hidden', 'true');
  } finally {
    root.remove();
  }
});

describe('with an app element', () => {
  it('makes the app inert while open', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <GlobalModal />
      </OverlayContextProvider>,
      {wrapper, container: app}
    );

    act(() => openModal(({Header}) => <Header title="Sign in" />));
    expect(app).toHaveAttribute('inert');

    await userEvent.click(screen.getByRole('button', {name: 'Close Modal'}));
    await waitFor(() => expect(app).not.toHaveAttribute('inert'));
  });

  it('leaves a browser extension node from before it opened usable', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    const extension = await addBrowserExtensionNode();
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <GlobalModal />
      </OverlayContextProvider>,
      {wrapper, container: app}
    );
    try {
      act(() => openModal(({Body}) => <Body>Sign in</Body>));

      expect(extension).not.toHaveAttribute('inert');
      expect(extension).not.toHaveAttribute('aria-hidden');
    } finally {
      extension.remove();
    }
  });

  it('leaves a browser extension node added while it is open usable', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <GlobalModal />
      </OverlayContextProvider>,
      {wrapper, container: app}
    );
    act(() => openModal(({Body}) => <Body>Sign in</Body>));

    const extension = await addBrowserExtensionNode();
    const onExtensionClick = jest.fn();
    extension.addEventListener('click', onExtensionClick);
    try {
      expect(extension).not.toHaveAttribute('inert');
      expect(extension).not.toHaveAttribute('aria-hidden');
      await userEvent.click(extension);
      expect(onExtensionClick).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('dialog')).toHaveTextContent('Sign in');
    } finally {
      extension.remove();
    }
  });
});

it('never makes a browser extension node inert without an app element', async () => {
  render(<GlobalModal />, {wrapper});
  act(() => openModal(({Body}) => <Body>Sign in</Body>));

  const extension = await addBrowserExtensionNode();
  try {
    expect(extension).not.toHaveAttribute('inert');
  } finally {
    extension.remove();
  }
});

it('closes only on pathname changes and skips the onClose callback', async () => {
  const onClose = jest.fn();
  openModal(({Body}) => <Body>Route integration</Body>, {onClose});
  const {rerender} = render(
    <OverlayContextProvider value={{location: {pathname: '/first', query: {}}}}>
      <GlobalModal />
    </OverlayContextProvider>,
    {wrapper}
  );
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  rerender(
    <OverlayContextProvider
      value={{location: {pathname: '/first', query: {page: '2'}, hash: '#section'}}}
    >
      <GlobalModal />
    </OverlayContextProvider>
  );
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  rerender(
    <OverlayContextProvider value={{location: {pathname: '/second', query: {}}}}>
      <GlobalModal />
    </OverlayContextProvider>
  );
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(onClose).not.toHaveBeenCalled();
});

it('names the dialog with its title', () => {
  render(<GlobalModal />, {wrapper});
  act(() =>
    openModal(({Header, Body}) => (
      <div>
        <Header title="Delete project" />
        <Body>Are you sure?</Body>
      </div>
    ))
  );
  expect(screen.getByRole('dialog', {name: 'Delete project'})).toBeInTheDocument();
  expect(
    screen.getByRole('heading', {level: 2, name: 'Delete project'})
  ).toBeInTheDocument();
});

it('describes the dialog with its description', () => {
  render(<GlobalModal />, {wrapper});
  act(() =>
    openModal(({Header}) => (
      <Header title="Delete project" description="This cannot be undone." />
    ))
  );
  expect(
    screen.getByRole('dialog', {name: 'Delete project'})
  ).toHaveAccessibleDescription('This cannot be undone.');
  expect(screen.getByText('This cannot be undone.')).toBeInTheDocument();
});

it('names the dialog with aria-label and draws no header', () => {
  render(<GlobalModal />, {wrapper});
  act(() => openModal(({Header}) => <Header aria-label="Delete project" />));
  expect(screen.getByRole('dialog', {name: 'Delete project'})).toBeInTheDocument();
  expect(screen.queryByRole('heading')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', {name: 'Close Modal'})).not.toBeInTheDocument();
});

it('leaves the dialog unnamed when it has no header', () => {
  render(<GlobalModal />, {wrapper});
  act(() => openModal(({Body}) => <Body>No title</Body>));
  expect(screen.getByRole('dialog')).toHaveAccessibleName('');
});

describe('standalone error recovery', () => {
  let consoleError: jest.SpyInstance;
  beforeEach(() => {
    consoleError = jest.spyOn(console, 'error').mockImplementation(() => {});
  });
  afterEach(() => {
    consoleError.mockRestore();
  });

  it('contains renderer errors and resets a failed renderer for a new open', async () => {
    render(<GlobalModal />, {wrapper});
    let shouldThrow = true;
    const renderer = () => {
      if (shouldThrow) {
        throw new Error('Dialog failed');
      }
      return <input aria-label="Recovered draft" />;
    };
    act(() => openModal(renderer));
    expect(screen.getByRole('alert')).toHaveTextContent(
      'There was a problem rendering the dialog.'
    );
    shouldThrow = false;
    act(() => openModal(renderer));
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Recovered draft'}),
      'Kept'
    );
    act(() => openModal(renderer));
    expect(screen.getByRole('textbox', {name: 'Recovered draft'})).toHaveValue('Kept');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('can dismiss a failed dialog when automatic dismissal is disabled', async () => {
    const onClose = jest.fn();
    render(<GlobalModal />, {wrapper});
    act(() =>
      openModal(
        () => {
          throw new Error('Dialog failed');
        },
        {closeEvents: 'none', onClose}
      )
    );
    await userEvent.click(screen.getByRole('button', {name: 'Dismiss error'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(onClose).toHaveBeenCalledWith('close-button');
  });
});

it('preserves a healthy modal when opened again', async () => {
  render(<GlobalModal />, {wrapper});
  const renderer = () => <input aria-label="Modal draft" />;

  act(() => openModal(renderer));
  await userEvent.type(screen.getByRole('textbox', {name: 'Modal draft'}), 'Unsaved');

  act(() => openModal(renderer));

  expect(screen.getByRole('textbox', {name: 'Modal draft'})).toHaveValue('Unsaved');
});

it('sizes the portal to the viewport only while a modal is open', async () => {
  render(<GlobalModal />, {wrapper});

  act(() => openModal(({Body}) => <Body>Sized</Body>));
  const dialog = screen.getByRole('dialog');
  // oxlint-disable-next-line testing-library/no-node-access -- Check the portal's own styles.
  const portal = dialog.closest<HTMLElement>('[data-overlay="modal"]');
  expect(portal).toHaveStyle({
    position: 'fixed',
    inset: '0',
    zIndex: String(lightTheme.zIndex.modal),
  });

  act(() => closeModal());
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(portal?.style.position).toBe('');
  expect(portal?.style.inset).toBe('');
  expect(portal?.style.zIndex).toBe('');
});

it('opens and closes through package actions', async () => {
  render(<GlobalModal />, {wrapper});

  act(() => openModal(() => <div data-test-id="modal-test">Hi</div>));

  expect(screen.getByTestId('modal-test')).toBeInTheDocument();

  act(() => closeModal());

  await waitForElementToBeRemoved(screen.queryByTestId('modal-test'));
  expect(screen.queryByTestId('modal-test')).not.toBeInTheDocument();
});

it('calls onClose handler when close button is clicked', async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header}) => (
        <div id="modal-test">
          <Header title="Header" />
          Hi
        </div>
      ),
      {onClose: closeSpy}
    )
  );

  await userEvent.click(screen.getByRole('button', {name: 'Close Modal'}));

  expect(closeSpy).toHaveBeenCalled();
});

it('calls onClose handler when modal is clicked out of', async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header}) => (
        <div id="modal-test">
          <Header title="Header" />
          Hi
        </div>
      ),
      {onClose: closeSpy}
    )
  );

  await userEvent.click(screen.getByTestId('modal-backdrop'));

  expect(closeSpy).toHaveBeenCalledWith('backdrop-click');
});

it('stays open when a press starts in the dialog and ends on the backdrop', async () => {
  render(<GlobalModal />, {wrapper});
  const onClose = jest.fn();
  act(() => openModal(({Body}) => <Body>Select text</Body>, {onClose}));

  await userEvent.pointer([
    {target: screen.getByText('Select text'), keys: '[MouseLeft>]'},
    {target: screen.getByTestId('modal-backdrop'), keys: '[/MouseLeft]'},
  ]);

  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByRole('dialog')).toBeInTheDocument();
});

it('calls onClose handler when escape key is pressed', async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header}) => (
        <div id="modal-test">
          <Header title="Header" />
          Hi
        </div>
      ),
      {onClose: closeSpy}
    )
  );

  expect(screen.getByText('Hi')).toBeInTheDocument();
  await userEvent.keyboard('{Escape}');

  expect(closeSpy).toHaveBeenCalledWith('escape-key');
});

it('calls onClose handler when closeModal prop is called', async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(({closeModal: cm}) => <button onClick={cm}>Yo</button>, {onClose: closeSpy})
  );

  await userEvent.click(screen.getByRole('button', {name: 'Yo'}));

  expect(closeSpy).toHaveBeenCalled();
});

it('ignores outside clicks without a backdrop', async () => {
  render(<GlobalModal />, {wrapper});
  const onClose = jest.fn();
  act(() => openModal(({Body}) => <Body>Details</Body>, {backdrop: false, onClose}));

  await userEvent.click(screen.getByTestId('modal-backdrop'));

  expect(onClose).not.toHaveBeenCalled();
  expect(screen.getByRole('dialog')).toHaveTextContent('Details');
});

it("ignores click out with closeEvents: 'escape-key'", async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header}) => (
        <div data-test-id="modal-test">
          <Header title="Header" />
          Hi
        </div>
      ),
      {closeEvents: 'escape-key', onClose: closeSpy}
    )
  );

  expect(screen.getByTestId('modal-test')).toBeInTheDocument();

  await userEvent.click(screen.getByTestId('modal-backdrop'));
  expect(screen.getByTestId('modal-test')).toBeInTheDocument();
  expect(closeSpy).not.toHaveBeenCalled();

  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(closeSpy).toHaveBeenCalled();
});

it("ignores escape key with closeEvents: 'backdrop-click'", async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header}) => (
        <div data-test-id="modal-test">
          <Header title="Header" />
          Hi
        </div>
      ),
      {closeEvents: 'backdrop-click', onClose: closeSpy}
    )
  );

  expect(screen.getByTestId('modal-test')).toBeInTheDocument();

  await userEvent.keyboard('{Escape}');
  expect(screen.getByTestId('modal-test')).toBeInTheDocument();
  expect(closeSpy).not.toHaveBeenCalled();

  await userEvent.click(screen.getByTestId('modal-backdrop'));
  expect(closeSpy).toHaveBeenCalled();
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});

it("ignores backdrop click and escape key when with closeEvents: 'none'", async () => {
  render(<GlobalModal />, {wrapper});
  const closeSpy = jest.fn();

  act(() =>
    openModal(
      ({Header, closeModal: close}) => (
        <div data-test-id="modal-test">
          <Header title="Header" />
          Hi
          <button onClick={close}>Done</button>
        </div>
      ),
      {closeEvents: 'none', onClose: closeSpy}
    )
  );

  expect(screen.getByTestId('modal-test')).toBeInTheDocument();

  await userEvent.click(screen.getByTestId('modal-backdrop'));
  expect(closeSpy).not.toHaveBeenCalled();

  await userEvent.keyboard('{Escape}');
  expect(closeSpy).not.toHaveBeenCalled();

  await userEvent.click(screen.getByRole('button', {name: 'Done'}));
  expect(closeSpy).toHaveBeenCalled();
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});

it("closes from the header close button even with closeEvents: 'none'", async () => {
  render(<GlobalModal />, {wrapper});
  const onClose = jest.fn();

  act(() =>
    openModal(({Header}) => <Header title="Required" />, {closeEvents: 'none', onClose})
  );

  await userEvent.click(screen.getByRole('button', {name: 'Close Modal'}));
  expect(onClose).toHaveBeenCalledWith('close-button');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
});

it('restores focus to the button that opened the modal', async () => {
  render(<GlobalModal />, {wrapper});
  render(
    <button
      onClick={() =>
        openModal(() => (
          <div>
            <input autoFocus />
          </div>
        ))
      }
    >
      Open Modal
    </button>
  );

  await userEvent.click(screen.getByRole('button', {name: 'Open Modal'}));
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  expect(screen.getByRole('textbox')).toHaveFocus();

  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

  expect(screen.getByRole('button', {name: 'Open Modal'})).toHaveFocus();
});

it('restores focus to the button focused when a keyboard shortcut opens the modal', async () => {
  render(<GlobalModal />, {wrapper});
  render(<button>My Button</button>);

  screen.getByRole('button', {name: 'My Button'}).focus();
  expect(screen.getByRole('button', {name: 'My Button'})).toHaveFocus();

  act(() =>
    openModal(() => (
      <div>
        <input autoFocus />
      </div>
    ))
  );
  expect(screen.getByRole('dialog')).toBeInTheDocument();
  expect(screen.getByRole('textbox')).toHaveFocus();

  await userEvent.keyboard('{Escape}');
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

  expect(screen.getByRole('button', {name: 'My Button'})).toHaveFocus();
});

it('renders interactive tooltip inside the modal', async () => {
  render(<GlobalModal />, {wrapper});

  const buttonClick = jest.fn();

  act(() =>
    openModal(({Header, Body}) => (
      <div>
        <Header title="Settings" />
        <Body>
          <InfoText
            aria-label="Actions"
            title={<button onClick={buttonClick}>Click me</button>}
          >
            Hi
          </InfoText>
        </Body>
      </div>
    ))
  );

  const modal = screen.getByRole('dialog', {name: 'Settings'});
  await userEvent.hover(screen.getByText('Hi'));
  const actions = await screen.findByRole('dialog', {name: 'Actions'});
  await userEvent.click(within(actions).getByRole('button', {name: 'Click me'}));

  expect(buttonClick).toHaveBeenCalled();
  expect(modal).toBeInTheDocument();
});

describe('useModal', () => {
  it('opens and closes modal via hook', async () => {
    render(<GlobalModal />, {wrapper});

    const {result} = renderHook(() => useModal());

    expect(result.current.isOpen).toBe(false);

    act(() => {
      result.current.openModal(() => <div data-test-id="hook-modal">Hello</div>);
    });

    expect(screen.getByTestId('hook-modal')).toBeInTheDocument();
    expect(result.current.isOpen).toBe(true);

    act(() => {
      result.current.closeModal();
    });

    await waitForElementToBeRemoved(screen.queryByTestId('hook-modal'));
    expect(result.current.isOpen).toBe(false);
  });
});

describe('hotkeys', () => {
  function PageHotkey({callback}: {callback: () => void}) {
    useHotkeys([{hotkey: 'Mod+B', callback}]);
    return null;
  }

  function AlwaysAvailableHotkey({callback}: {callback: () => void}) {
    useHotkeys([{hotkey: 'Mod+K', callback}]);
    return null;
  }

  function ModalHotkey({callback}: {callback: () => void}) {
    useHotkeys([{hotkey: 'ArrowRight', callback}]);
    return null;
  }

  afterEach(() => {
    HotkeyManager.resetInstance();
  });

  it('suspends page hotkeys while open, wherever focus is', async () => {
    const pageCallback = jest.fn();
    render(
      <Fragment>
        <PageHotkey callback={pageCallback} />
        <GlobalModal />
      </Fragment>,
      {wrapper}
    );

    act(() => openModal(({Body}) => <Body>Modal text</Body>));
    await userEvent.keyboard('{Control>}b{/Control}');
    expect(pageCallback).not.toHaveBeenCalled();

    // Focus outside the dialog, such as on the page body.
    act(() => screen.getByRole('dialog').blur());
    expect(document.body).toHaveFocus();
    await userEvent.keyboard('{Control>}b{/Control}');
    expect(pageCallback).not.toHaveBeenCalled();

    act(() => closeModal());
    await userEvent.keyboard('{Control>}b{/Control}');
    expect(pageCallback).toHaveBeenCalledTimes(1);
  });

  it('runs hotkeys registered inside the modal', async () => {
    const modalCallback = jest.fn();
    render(<GlobalModal />, {wrapper});

    act(() =>
      openModal(({Body}) => (
        <Body>
          <ModalHotkey callback={modalCallback} />
        </Body>
      ))
    );
    await userEvent.keyboard('{ArrowRight}');
    expect(modalCallback).toHaveBeenCalledTimes(1);
  });

  it('keeps hotkeys inside AlwaysAvailableHotkeys running', async () => {
    const alwaysAvailableCallback = jest.fn();
    render(
      <Fragment>
        <AlwaysAvailableHotkeys>
          <AlwaysAvailableHotkey callback={alwaysAvailableCallback} />
        </AlwaysAvailableHotkeys>
        <GlobalModal />
      </Fragment>,
      {wrapper}
    );

    act(() => openModal(({Body}) => <Body>Modal text</Body>));
    await userEvent.keyboard('{Control>}k{/Control}');
    expect(alwaysAvailableCallback).toHaveBeenCalledTimes(1);
  });
});
