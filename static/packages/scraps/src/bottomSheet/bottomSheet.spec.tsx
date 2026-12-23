import {Fragment, useState, type ReactNode} from 'react';
import {ThemeProvider} from '@emotion/react';
import {act, fireEvent, render, screen, waitFor, within} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {expectTypeOf} from 'expect-type';

import {BottomSheet, type BottomSheetProps} from '@sentry/scraps/bottomSheet';
import {GlobalDrawer, useDrawer} from '@sentry/scraps/drawer';
import {useHotkeys} from '@sentry/scraps/hotkey';
import {InfoText} from '@sentry/scraps/info';
import {closeModal, GlobalModal, openModal} from '@sentry/scraps/modal';
import {OverlayContextProvider} from '@sentry/scraps/overlayContext';
import {lightTheme} from '@sentry/scraps/theme';

import {addBrowserExtensionNode} from '../../test/browserExtension';

function Wrapper({children}: {children: ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

function SheetTrigger() {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <Fragment>
      <button onClick={() => setIsOpen(true)}>Open sheet</button>
      <BottomSheet isOpen={isOpen} onOpenChange={setIsOpen} aria-label="Sheet">
        <button>Sheet action</button>
      </BottomSheet>
    </Fragment>
  );
}

function ModalOpener() {
  return (
    <button
      onClick={() =>
        openModal(({Body}) => (
          <Body>
            Modal content
            <SheetTrigger />
          </Body>
        ))
      }
    >
      Open modal
    </button>
  );
}

function DrawerOpener() {
  const {openDrawer, isDrawerOpen} = useDrawer();

  return (
    <Fragment>
      <span>{isDrawerOpen ? 'drawer open' : 'drawer closed'}</span>
      <button
        onClick={() =>
          openDrawer(
            () => (
              <Fragment>
                Drawer content
                <SheetTrigger />
              </Fragment>
            ),
            {ariaLabel: 'Drawer'}
          )
        }
      >
        Open drawer
      </button>
    </Fragment>
  );
}

function Example({
  children,
  onOpenChange,
}: {
  children?: ReactNode;
  onOpenChange?: (isOpen: boolean) => void;
}) {
  const [isOpen, setIsOpen] = useState(false);

  return (
    <Fragment>
      <button onClick={() => setIsOpen(true)}>Open details</button>
      <button>Outside action</button>
      <BottomSheet
        isOpen={isOpen}
        onOpenChange={open => {
          onOpenChange?.(open);
          setIsOpen(open);
        }}
        aria-label="Details"
      >
        {children}
        <button>First action</button>
        <button onClick={() => setIsOpen(false)}>Close details</button>
      </BottomSheet>
    </Fragment>
  );
}

function PageHotkey({callback}: {callback: () => void}) {
  useHotkeys([{hotkey: 'Mod+B', callback}]);
  return null;
}

function touchPointer(target: HTMLElement, type: string, clientY: number) {
  fireEvent(
    target,
    new PointerEvent(type, {
      bubbles: true,
      buttons: type === 'pointerup' ? 0 : 1,
      clientY,
      isPrimary: true,
      pointerId: 1,
      pointerType: 'touch',
    })
  );
}

function touchMove(target: HTMLElement, clientY: number) {
  return fireEvent.touchMove(target, {touches: [{clientY}]});
}

async function nextFrame() {
  await act(() => new Promise<void>(resolve => requestAnimationFrame(() => resolve())));
}

function setScrollPosition(region: HTMLElement, scrollTop: number) {
  // jsdom provides neither layout nor the longhand for overflow: auto.
  region.style.overflowY = 'auto';
  Object.defineProperties(region, {
    clientHeight: {value: 200},
    scrollHeight: {value: 800},
  });
  region.scrollTop = scrollTop;
}

describe('BottomSheet', () => {
  it('keeps focus on the sheet when grabbing the handle above an input', async () => {
    render(
      <Example>
        <input aria-label="Search options" />
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    const sheet = screen.getByRole('dialog', {name: 'Details'});
    const user = userEvent.setup();
    await user.pointer({
      keys: '[MouseLeft>]',
      target: within(sheet).getByTestId('bottom-sheet-handle'),
    });
    expect(sheet).toHaveFocus();
    await user.pointer('[/MouseLeft]');
  });

  it('requires exactly one of aria-label or aria-labelledby', () => {
    type Base = {
      children: ReactNode;
      isOpen: boolean;
      onOpenChange: (isOpen: boolean) => void;
    };

    expectTypeOf<Base>().not.toExtend<BottomSheetProps>();
    expectTypeOf<Base & {'aria-label': string}>().toExtend<BottomSheetProps>();
    expectTypeOf<Base & {'aria-labelledby': string}>().toExtend<BottomSheetProps>();
    expectTypeOf<
      Base & {'aria-label': string; 'aria-labelledby': string}
    >().not.toExtend<BottomSheetProps>();
  });

  it('renders a named modal dialog only when opened', async () => {
    render(<Example />, {wrapper: Wrapper});

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByTestId('bottom-sheet-underlay')).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(screen.getByRole('dialog', {name: 'Details'})).toHaveAttribute(
      'aria-modal',
      'true'
    );
  });

  it('uses the referenced heading as the dialog name', () => {
    function NamedSheet() {
      return (
        <BottomSheet isOpen onOpenChange={() => {}} aria-labelledby="details-heading">
          <h2 id="details-heading">Project details</h2>
        </BottomSheet>
      );
    }
    render(<NamedSheet />, {wrapper: Wrapper});

    expect(screen.getByRole('dialog', {name: 'Project details'})).toBeInTheDocument();
  });

  it('closes on Escape and returns focus to the trigger', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    const trigger = screen.getByRole('button', {name: 'Open details'});
    await userEvent.click(trigger);
    await userEvent.keyboard('{Escape}');

    expect(onOpenChange.mock.calls).toEqual([[false]]);
    await waitFor(() => expect(trigger).toHaveFocus());
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('suspends page hotkeys while open', async () => {
    const pageCallback = jest.fn();
    render(
      <Fragment>
        <PageHotkey callback={pageCallback} />
        <Example />
      </Fragment>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.keyboard('{Control>}b{/Control}');
    expect(pageCallback).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Close details'}));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await userEvent.keyboard('{Control>}b{/Control}');
    expect(pageCallback).toHaveBeenCalledTimes(1);
  });

  it('stays open when a child handles Escape', async () => {
    const onOpenChange = jest.fn();
    render(
      <Example onOpenChange={onOpenChange}>
        <input aria-label="Search" onKeyDown={event => event.preventDefault()} />
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.click(screen.getByRole('textbox', {name: 'Search'}));
    await userEvent.keyboard('{Escape}');

    expect(onOpenChange).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog', {name: 'Details'})).toBeInTheDocument();
  });

  it('closes on a backdrop press', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.click(screen.getByTestId('bottom-sheet-underlay'));

    expect(onOpenChange.mock.calls).toEqual([[false]]);
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });

  it('closes on a downward drag from content that fits in the sheet', async () => {
    const onOpenChange = jest.fn();
    render(
      <BottomSheet isOpen onOpenChange={onOpenChange} aria-label="Details">
        Project details
      </BottomSheet>,
      {wrapper: Wrapper}
    );

    const sheet = screen.getByRole('dialog', {name: 'Details'});
    Object.defineProperty(sheet, 'offsetHeight', {value: 400});
    const content = screen.getByText('Project details');
    touchPointer(content, 'pointerdown', 100);
    touchPointer(content, 'pointermove', 280);
    await nextFrame();
    touchPointer(content, 'pointerup', 280);

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it.each(['touchmove', 'pointermove'])(
    'closes on a downward pull from the top of scrolling content with %s first',
    async firstEvent => {
      const onOpenChange = jest.fn();
      render(
        <BottomSheet isOpen onOpenChange={onOpenChange} aria-label="Details">
          <section aria-label="Projects">Project list</section>
        </BottomSheet>,
        {wrapper: Wrapper}
      );

      const sheet = screen.getByRole('dialog', {name: 'Details'});
      Object.defineProperty(sheet, 'offsetHeight', {value: 400});
      const content = screen.getByRole('region', {name: 'Projects'});
      setScrollPosition(content, 0);

      touchPointer(content, 'pointerdown', 100);
      if (firstEvent === 'pointermove') {
        touchPointer(content, 'pointermove', 120);
      }
      expect(touchMove(content, 120)).toBe(false);
      if (firstEvent === 'touchmove') {
        touchPointer(content, 'pointermove', 120);
      }
      touchPointer(content, 'pointermove', 280);
      await nextFrame();
      touchPointer(content, 'pointerup', 280);

      await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    }
  );

  it.each([
    {description: 'starts below the top', scrollTop: 50, firstY: 120},
    {description: 'starts upward at the top', scrollTop: 0, firstY: 80},
  ])('keeps scrolling when the gesture $description', async ({scrollTop, firstY}) => {
    const onOpenChange = jest.fn();
    render(
      <BottomSheet isOpen onOpenChange={onOpenChange} aria-label="Details">
        <section aria-label="Projects">Project list</section>
      </BottomSheet>,
      {wrapper: Wrapper}
    );

    const content = screen.getByRole('region', {name: 'Projects'});
    setScrollPosition(content, scrollTop);
    touchPointer(content, 'pointerdown', 100);
    expect(touchMove(content, firstY)).toBe(true);
    touchPointer(content, 'pointermove', firstY);

    content.scrollTop = 0;
    touchPointer(content, 'pointermove', 280);
    expect(touchMove(content, 280)).toBe(true);
    await nextFrame();
    touchPointer(content, 'pointerup', 280);
    await nextFrame();

    expect(onOpenChange).not.toHaveBeenCalled();
  });

  it('focuses the dialog on open and cycles Tab within it', async () => {
    render(<Example />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    const dialog = screen.getByRole('dialog', {name: 'Details'});
    const first = within(dialog).getByRole('button', {name: 'First action'});
    const last = within(dialog).getByRole('button', {name: 'Close details'});
    expect(dialog).toHaveFocus();
    await userEvent.tab();
    expect(first).toHaveFocus();
    await userEvent.tab({shift: true});
    expect(last).toHaveFocus();
    await userEvent.tab();
    expect(first).toHaveFocus();
  });

  it('focuses the dialog when opened with the keyboard', async () => {
    render(<Example />, {wrapper: Wrapper});

    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Open details'})).toHaveFocus();
    await userEvent.keyboard('{Enter}');

    expect(screen.getByRole('dialog', {name: 'Details'})).toHaveFocus();
  });

  it('preserves focus when a child takes focus on mount', async () => {
    render(
      <Example>
        <input aria-label="Search details" ref={input => input?.focus()} />
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(screen.getByRole('textbox', {name: 'Search details'})).toHaveFocus();
  });

  it('closes from the hidden Dismiss buttons for screen readers', async () => {
    const onOpenChange = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    const dialog = screen.getByRole('dialog', {name: 'Details'});
    expect(within(dialog).getAllByRole('button', {name: 'Dismiss'})).toHaveLength(2);
    await userEvent.click(within(dialog).getAllByRole('button', {name: 'Dismiss'})[0]!);

    expect(onOpenChange.mock.calls).toEqual([[false]]);
  });

  it('lets the keyboard reach a tooltip link and dismiss it without closing the sheet', async () => {
    render(
      <Example>
        <InfoText aria-label="Plans" title={<a href="/plans/">Compare plans</a>}>
          90 days
        </InfoText>
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.tab();
    const trigger = screen.getByText('90 days');
    expect(trigger).toHaveFocus();
    await userEvent.tab();
    const link = screen.getByRole('link', {name: 'Compare plans'});
    expect(link).toHaveFocus();
    await userEvent.tab({shift: true});
    expect(trigger).toHaveFocus();
    await userEvent.tab();
    await userEvent.tab();
    const next = screen.getByRole('button', {name: 'First action'});
    expect(next).toHaveFocus();

    await userEvent.tab({shift: true});
    expect(trigger).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('link', {name: 'Compare plans'})).toHaveFocus();
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('link', {name: 'Compare plans'})).not.toBeInTheDocument();
    expect(screen.getByRole('dialog', {name: 'Details'})).toBeInTheDocument();
    expect(trigger).toHaveFocus();
    await userEvent.tab();
    expect(next).toHaveFocus();
  });

  it('keeps tooltips interactive', async () => {
    const onClick = jest.fn();
    render(
      <Example>
        <InfoText
          aria-label="Retention"
          title={<button onClick={onClick}>Tooltip action</button>}
        >
          Retention
        </InfoText>
      </Example>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    await userEvent.hover(screen.getByText('Retention'));
    await userEvent.click(await screen.findByRole('button', {name: 'Tooltip action'}));

    expect(onClick).toHaveBeenCalled();
  });

  it('hides the page from assistive technology while the sheet is open', async () => {
    render(<Example />, {wrapper: Wrapper});

    expect(screen.getByRole('button', {name: 'Outside action'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    expect(
      screen.queryByRole('button', {name: 'Outside action'})
    ).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Close details'}));
    expect(
      await screen.findByRole('button', {name: 'Outside action'})
    ).toBeInTheDocument();
  });

  it('makes the app inert while open', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <Example />
      </OverlayContextProvider>,
      {wrapper: Wrapper, container: app}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));
    expect(app).toHaveAttribute('inert');

    await userEvent.click(screen.getByRole('button', {name: 'Close details'}));
    await waitFor(() => expect(app).not.toHaveAttribute('inert'));
  });

  it('leaves a browser extension node added while it is open usable', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <Example />
      </OverlayContextProvider>,
      {wrapper: Wrapper, container: app}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    const extension = await addBrowserExtensionNode();
    try {
      expect(extension).not.toHaveAttribute('inert');
      expect(extension).not.toHaveAttribute('aria-hidden');
    } finally {
      extension.remove();
    }
  });

  it('never makes a browser extension node inert without an app element', async () => {
    render(<Example />, {wrapper: Wrapper});
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    const extension = await addBrowserExtensionNode();
    try {
      expect(extension).not.toHaveAttribute('inert');
    } finally {
      extension.remove();
    }
  });

  it('stays open and lets the press through on a browser extension node', async () => {
    const onOpenChange = jest.fn();
    const onExtensionClick = jest.fn();
    render(<Example onOpenChange={onOpenChange} />, {wrapper: Wrapper});
    await userEvent.click(screen.getByRole('button', {name: 'Open details'}));

    const extension = await addBrowserExtensionNode();
    extension.addEventListener('click', onExtensionClick);
    try {
      await userEvent.click(extension);

      expect(onExtensionClick).toHaveBeenCalledTimes(1);
      expect(onOpenChange).not.toHaveBeenCalled();
    } finally {
      extension.remove();
    }
  });
});

describe('BottomSheet inside a GlobalModal', () => {
  beforeEach(() => {
    jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
  });

  afterEach(() => {
    closeModal();
    jest.restoreAllMocks();
  });

  async function openSheetInModal() {
    render(
      <Fragment>
        <ModalOpener />
        <GlobalModal />
      </Fragment>,
      {wrapper: Wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open modal'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Open sheet'}));
    return screen.getByRole('dialog', {name: 'Sheet'});
  }

  it('moves focus into the sheet and keeps it there', async () => {
    const sheet = await openSheetInModal();

    expect(sheet).toHaveFocus();
    await userEvent.tab();
    expect(within(sheet).getByRole('button', {name: 'Sheet action'})).toHaveFocus();
  });

  it('makes the modal inert while the sheet is open', async () => {
    render(
      <Fragment>
        <ModalOpener />
        <GlobalModal />
      </Fragment>,
      {wrapper: Wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open modal'}));
    const modal = await screen.findByRole('dialog');
    await userEvent.click(within(modal).getByRole('button', {name: 'Open sheet'}));

    expect(screen.getByRole('dialog', {name: 'Sheet'})).toBeInTheDocument();
    expect(modal).toHaveAttribute('inert');
  });

  it('closes only the sheet on Escape and returns focus to its trigger', async () => {
    await openSheetInModal();
    await userEvent.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', {name: 'Sheet'})).not.toBeInTheDocument()
    );
    expect(screen.getByText('Modal content')).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByRole('button', {name: 'Open sheet'})).toHaveFocus()
    );
  });

  it('closes only the sheet on a backdrop press', async () => {
    await openSheetInModal();
    await userEvent.click(screen.getByTestId('bottom-sheet-underlay'));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', {name: 'Sheet'})).not.toBeInTheDocument()
    );
    expect(screen.getByText('Modal content')).toBeInTheDocument();
  });
});

describe('BottomSheet inside a GlobalDrawer', () => {
  beforeEach(() => {
    jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  async function openSheetInDrawer() {
    render(
      <GlobalDrawer>
        <DrawerOpener />
      </GlobalDrawer>,
      {wrapper: Wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open drawer'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Open sheet'}));
    return screen.getByRole('dialog', {name: 'Sheet'});
  }

  it('moves focus into the sheet and keeps it there', async () => {
    const sheet = await openSheetInDrawer();

    expect(sheet).toHaveFocus();
    await userEvent.tab();
    expect(within(sheet).getByRole('button', {name: 'Sheet action'})).toHaveFocus();
  });

  it('closes only the sheet on Escape', async () => {
    await openSheetInDrawer();
    await userEvent.keyboard('{Escape}');

    await waitFor(() =>
      expect(screen.queryByRole('dialog', {name: 'Sheet'})).not.toBeInTheDocument()
    );
    expect(screen.getByText('drawer open')).toBeInTheDocument();
  });

  it('closes only the sheet on a backdrop press', async () => {
    await openSheetInDrawer();
    await userEvent.click(screen.getByTestId('bottom-sheet-underlay'));

    await waitFor(() =>
      expect(screen.queryByRole('dialog', {name: 'Sheet'})).not.toBeInTheDocument()
    );
    expect(screen.getByText('drawer open')).toBeInTheDocument();
  });

  it('keeps the drawer open on a touch on the sheet backdrop', async () => {
    await openSheetInDrawer();
    fireEvent.touchStart(screen.getByTestId('bottom-sheet-underlay'));

    expect(screen.getByText('drawer open')).toBeInTheDocument();
    expect(screen.getByRole('dialog', {name: 'Sheet'})).toBeInTheDocument();
  });

  it('keeps the drawer open when pressing inside the sheet', async () => {
    const sheet = await openSheetInDrawer();
    await userEvent.click(within(sheet).getByRole('button', {name: 'Sheet action'}));

    expect(screen.getByText('drawer open')).toBeInTheDocument();
  });
});
