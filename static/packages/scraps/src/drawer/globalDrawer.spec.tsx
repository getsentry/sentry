import type * as React from 'react';
import {createRef, Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {fireEvent, render, screen, waitFor} from '@testing-library/react';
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
  // Drawers left open are unmounted after each test, which releases the scroll
  // lock and calls scrollTo.
  beforeAll(() => {
    jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
  });

  afterEach(() => {
    closeModal();
  });

  afterAll(() => {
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
    expect(document.body).toHaveStyle({position: 'fixed'});
    await userEvent.click(screen.getByRole('button', {name: 'Close Drawer'}));
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.body).not.toHaveStyle({position: 'fixed'});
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
    render(
      <Fragment>
        <GlobalDrawer>
          <DrawerControl>
            <button
              onClick={() =>
                openModal(({CloseButton}) => (
                  <Fragment>
                    <CloseButton />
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
      </Fragment>,
      {wrapper}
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

  it('closes on an outside click', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl />
        <button>Outside</button>
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Outside'}));
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
  });

  it('closes on an outside mousedown whose target is a text node', async () => {
    const shouldCloseOnInteractOutside = jest.fn(() => true);
    render(
      <GlobalDrawer>
        <DrawerControl options={{shouldCloseOnInteractOutside}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();

    const textNode = document.createTextNode('Outside text');
    document.body.append(textNode);
    fireEvent.mouseDown(textNode);
    textNode.remove();

    expect(shouldCloseOnInteractOutside).toHaveBeenCalledWith(document.body);
    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
  });

  it('closes on an outside mousedown whose target is the document', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();

    fireEvent.mouseDown(document);

    await waitFor(() =>
      expect(screen.queryByRole('complementary')).not.toBeInTheDocument()
    );
  });

  it('respects shouldCloseOnInteractOutside for a document mousedown', async () => {
    const shouldCloseOnInteractOutside = jest.fn(() => false);
    render(
      <GlobalDrawer>
        <DrawerControl options={{shouldCloseOnInteractOutside}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Details'}));
    expect(await screen.findByText('Details content')).toBeInTheDocument();

    fireEvent.mouseDown(document);

    expect(shouldCloseOnInteractOutside).toHaveBeenCalledWith(document.documentElement);
    expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();
  });

  it('unlocks scrolling when a passive drawer replaces a locking drawer', async () => {
    render(
      <GlobalDrawer>
        <DrawerControl label="Locking" />
        <DrawerControl label="Passive" options={{mode: 'passive'}} />
      </GlobalDrawer>,
      {wrapper}
    );
    await userEvent.click(screen.getByRole('button', {name: 'Open Locking'}));
    expect(await screen.findByText('Locking content')).toBeInTheDocument();
    expect(document.body).toHaveStyle({position: 'fixed'});

    fireEvent.click(screen.getByRole('button', {name: 'Open Passive'}));
    expect(await screen.findByText('Passive content')).toBeInTheDocument();
    expect(document.body).not.toHaveStyle({position: 'fixed'});
  });

  it('keeps passive drawers open during outside interaction and navigation', async () => {
    const {rerender} = render(
      <OverlayContextProvider value={{location: {pathname: '/first', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{mode: 'passive'}} />
          <button>Outside</button>
        </GlobalDrawer>
      </OverlayContextProvider>,
      {wrapper}
    );
    const trigger = screen.getByRole('button', {name: 'Open Details'});
    await userEvent.click(trigger);
    expect(await screen.findByText('Details content')).toBeInTheDocument();
    expect(document.body).not.toHaveStyle({position: 'fixed'});
    expect(trigger).toHaveFocus();
    const outside = screen.getByRole('button', {name: 'Outside'});
    await userEvent.tab();
    expect(outside).toHaveFocus();
    await userEvent.click(outside);
    rerender(
      <OverlayContextProvider value={{location: {pathname: '/second', query: {}}}}>
        <GlobalDrawer>
          <DrawerControl options={{mode: 'passive'}} />
          <button>Outside</button>
        </GlobalDrawer>
      </OverlayContextProvider>
    );
    expect(screen.getByRole('complementary', {name: 'Details'})).toBeInTheDocument();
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
