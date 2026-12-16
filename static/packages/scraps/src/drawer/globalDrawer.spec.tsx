import type * as React from 'react';
import {createRef, Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {
  DrawerBody,
  DrawerHeader,
  GlobalDrawer,
  useDrawer,
  type DrawerOptions,
} from '@sentry/scraps/drawer';
import {GlobalModal, closeModal, openModal} from '@sentry/scraps/modal';
import {OverlayContextProvider} from '@sentry/scraps/overlayContext';
import {lightTheme} from '@sentry/scraps/theme';

import {addBrowserExtensionNode} from '../../test/browserExtension';
import {isInert} from '../../test/inert';

const wrapper = ({children}: {children: React.ReactNode}) => (
  <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>
);

function DrawerControl({
  children,
  label = 'Details',
  options,
}: {
  children?: React.ReactNode;
  label?: string;
  options?: Partial<DrawerOptions>;
}) {
  const {openDrawer, isDrawerOpen, isAnyDrawerOpen} = useDrawer();
  return (
    <Fragment>
      <button
        onClick={() =>
          openDrawer(
            () => (
              <Fragment>
                <DrawerHeader />
                <DrawerBody>
                  {label} content
                  {children}
                </DrawerBody>
              </Fragment>
            ),
            {ariaLabel: label, ...options}
          )
        }
      >
        Open {label}
      </button>
      <output aria-label={`${label} state`}>
        {isDrawerOpen ? 'mine' : isAnyDrawerOpen ? 'other' : 'closed'}
      </output>
    </Fragment>
  );
}

describe('GlobalDrawer', () => {
  beforeEach(() => {
    jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
  });

  afterEach(() => {
    closeModal();
    jest.restoreAllMocks();
  });
  it('opens, locks scrolling, and closes through the header without app providers', async () => {
    const onClose = jest.fn();
    render(
      <GlobalDrawer>
        <DrawerControl options={{onClose}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    expect(document.documentElement).toHaveStyle({overflow: 'hidden'});
    await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.documentElement).not.toHaveStyle({overflow: 'hidden'});
  });

  it('keeps keyboard focus in a blocking drawer and returns it on close', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl>
          <button>Drawer action</button>
        </DrawerControl>
        <button>Page action</button>
      </GlobalDrawer>,
      {wrapper}
    );

    const trigger = screen.getByRole('button', {name: 'Open Details'});
    await userEvent.tab();
    expect(trigger).toHaveFocus();
    await userEvent.keyboard('{Enter}');

    const closeButton = await screen.findByRole('button', {name: 'Close Drawer'});
    await waitFor(() => expect(closeButton).toHaveFocus());

    const drawerAction = screen.getByRole('button', {name: 'Drawer action'});
    await userEvent.tab({shift: true});
    expect(drawerAction).toHaveFocus();
    await userEvent.tab();
    expect(closeButton).toHaveFocus();

    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('keeps focus in a modal opened from the drawer until the modal closes', async () => {
    const app = document.body.appendChild(document.createElement('main'));
    render(
      <OverlayContextProvider value={{getAppElement: () => app}}>
        <GlobalDrawer>
          <DrawerControl>
            <button
              onClick={() =>
                openModal(({Header}) => (
                  <Fragment>
                    <Header title="Modal" />
                    <button>Modal action</button>
                  </Fragment>
                ))
              }
            >
              Open modal
            </button>
          </DrawerControl>
        </GlobalDrawer>
        <GlobalModal />
      </OverlayContextProvider>,
      {wrapper, container: app}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    const modalTrigger = await screen.findByRole('button', {name: 'Open modal'});
    await userEvent.click(modalTrigger);

    const closeModalButton = await screen.findByRole('button', {name: 'Close Modal'});
    await waitFor(() => expect(closeModalButton).toHaveFocus());
    await userEvent.tab({shift: true});
    expect(screen.getByRole('button', {name: 'Modal action'})).toHaveFocus();
    await userEvent.tab();
    expect(closeModalButton).toHaveFocus();

    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(modalTrigger).toHaveFocus());
    await userEvent.tab();
    expect(screen.getByRole('button', {name: 'Close Drawer'})).toHaveFocus();
  });

  it('keeps focus in an open modal when a drawer opens behind it', async () => {
    function OpenModal() {
      const {openDrawer} = useDrawer();
      return (
        <button
          onClick={() =>
            openModal(() => (
              <button
                onClick={() => openDrawer(() => <DrawerHeader />, {ariaLabel: 'Details'})}
              >
                Open drawer
              </button>
            ))
          }
        >
          Open modal
        </button>
      );
    }

    render(
      <GlobalDrawer>
        <OpenModal />
        <GlobalModal />
      </GlobalDrawer>,
      {wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open modal'}));
    const drawerTrigger = await screen.findByRole('button', {name: 'Open drawer'});
    await userEvent.click(drawerTrigger);
    await screen.findByRole('button', {name: 'Close Drawer', hidden: true});

    expect(drawerTrigger).toHaveFocus();
  });

  it('keeps open state scoped to the hook caller', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl label="First" />
        <DrawerControl label="Second" />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open First'}));
    expect(await screen.findByText('First content')).toBeInTheDocument();
    expect(screen.getByLabelText('First state')).toHaveTextContent('mine');
    expect(screen.getByLabelText('Second state')).toHaveTextContent('other');
  });

  it('closes on Escape', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
  });

  it('leaves Escape in a text field to a passive drawer\'s field', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl options={{mode: 'passive'}}>
          <input aria-label="Search" />
        </DrawerControl>
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    await userEvent.click(await screen.findByRole('textbox', {name: 'Search'}));
    await userEvent.keyboard('{Escape}');
    expect(screen.getByLabelText('Details state')).toHaveTextContent('mine');
  });

  it('closes on a backdrop click', async () => {
    const onClose = jest.fn();
    render(
      <GlobalDrawer>
        <DrawerControl options={{onClose}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    await userEvent.click(screen.getByTestId('drawer-backdrop'));
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('respects shouldCloseOnInteractOutside for a backdrop click', async () => {
    const shouldCloseOnInteractOutside = jest.fn(() => false);
    render(
      <GlobalDrawer>
        <DrawerControl options={{shouldCloseOnInteractOutside}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();

    const backdrop = screen.getByTestId('drawer-backdrop');
    await userEvent.click(backdrop);

    expect(shouldCloseOnInteractOutside).toHaveBeenCalledWith(backdrop);
    expect(shouldCloseOnInteractOutside).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();

    await userEvent.keyboard('{Escape}');
    await waitFor(() =>
      expect(
        screen.queryByRole('complementary', {name: 'Details'})
      ).not.toBeInTheDocument()
    );
  });

  it('stays open and lets the press through on a browser extension node', async () => {
    const onClose = jest.fn();
    const onExtensionClick = jest.fn();
    render(
      <GlobalDrawer>
        <DrawerControl options={{onClose}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();

    const extension = await addBrowserExtensionNode();
    extension.addEventListener('click', onExtensionClick);
    try {
      await userEvent.click(extension);

      expect(onExtensionClick).toHaveBeenCalledTimes(1);
      expect(onClose).not.toHaveBeenCalled();
      expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();
    } finally {
      extension.remove();
    }
  });

  describe('with an app element', () => {
    it('makes the app inert while a blocking drawer is open', async () => {
      const app = document.body.appendChild(document.createElement('main'));
      render(
        <OverlayContextProvider value={{getAppElement: () => app}}>
          <GlobalDrawer>
            <DrawerControl />
            <button>Page action</button>
          </GlobalDrawer>
        </OverlayContextProvider>,
        {wrapper, container: app}
      );
      const pageAction = screen.getByRole('button', {name: 'Page action'});

      await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
      expect(await screen.findByText('Details content')).toBeInTheDocument();
      expect(isInert(pageAction)).toBe(true);
      expect(isInert(screen.getByRole('button', {name: 'Close Drawer'}))).toBe(false);

      await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
      await waitFor(() => expect(isInert(pageAction)).toBe(false));
    });

    it('leaves the app usable while a passive drawer is open', async () => {
      const app = document.body.appendChild(document.createElement('main'));
      render(
        <OverlayContextProvider value={{getAppElement: () => app}}>
          <GlobalDrawer>
            <DrawerControl options={{mode: 'passive'}} />
            <button>Page action</button>
          </GlobalDrawer>
        </OverlayContextProvider>,
        {wrapper, container: app}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
      expect(await screen.findByText('Details content')).toBeInTheDocument();
      expect(isInert(screen.getByRole('button', {name: 'Page action'}))).toBe(false);
    });

    it('leaves a browser extension node usable', async () => {
      const app = document.body.appendChild(document.createElement('main'));
      render(
        <OverlayContextProvider value={{getAppElement: () => app}}>
          <GlobalDrawer>
            <DrawerControl />
          </GlobalDrawer>
        </OverlayContextProvider>,
        {wrapper, container: app}
      );
      await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
      expect(await screen.findByText('Details content')).toBeInTheDocument();

      const extension = await addBrowserExtensionNode();
      try {
        expect(extension).not.toHaveAttribute('inert');
        expect(extension).not.toHaveAttribute('aria-hidden');
      } finally {
        extension.remove();
      }
    });
  });

  it('keeps passive drawers open during outside interaction and navigation', async () => {
    const onOutsideClick = jest.fn();
    const {rerender} = render(
      <OverlayContextProvider value={{location: {pathname: '/first', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{mode: 'passive'}} />
          <button onClick={onOutsideClick}>Outside</button>
        </GlobalDrawer>
      </OverlayContextProvider>,
      {wrapper}
    );
    const trigger = screen.getByRole('button', {name: 'Open Details'});
    await userEvent.click(trigger);
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    expect(document.documentElement).not.toHaveStyle({overflow: 'hidden'});
    expect(trigger).toHaveFocus();
    const outside = screen.getByRole('button', {name: 'Outside'});
    await userEvent.tab();
    expect(outside).toHaveFocus();
    await userEvent.click(outside);
    expect(onOutsideClick).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();
    rerender(
      <OverlayContextProvider value={{location: {pathname: '/second', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{mode: 'passive'}} />
          <button>Outside</button>
        </GlobalDrawer>
      </OverlayContextProvider>
    );
    expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await waitFor(() =>
      expect(
        screen.queryByRole('complementary', {name: 'Details'})
      ).not.toBeInTheDocument()
    );
  });

  it('uses supplied navigation data without calling onClose', async () => {
    const onClose = jest.fn();
    const {rerender} = render(
      <OverlayContextProvider value={{location: {pathname: '/first', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{onClose}} />
        </GlobalDrawer>
      </OverlayContextProvider>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    rerender(
      <OverlayContextProvider value={{location: {pathname: '/second', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{onClose}} />
        </GlobalDrawer>
      </OverlayContextProvider>
    );
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
    expect(onClose).not.toHaveBeenCalled();
  });

  it('supplies header height to callers without changing their imports', () => {
    const headerRef = createRef<HTMLHeadingElement>();
    render(
      <OverlayContextProvider value={{headerHeight: '64px'}}>
        <GlobalDrawer>
          <DrawerHeader ref={headerRef} />
        </GlobalDrawer>
      </OverlayContextProvider>,
      {wrapper}
    );
    expect(headerRef.current).toHaveStyle({'--drawer-header-height': '64px'});
  });
  it('resolves an initial width without an app persistence adapter', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl options={{drawerWidth: '70%'}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    expect(screen.getByRole('complementary', {name: 'Details'})).toHaveStyle({
      '--drawer-width': '70%',
    });
  });
});
