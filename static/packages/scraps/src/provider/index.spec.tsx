import type * as React from 'react';
import {createContext, Fragment, useContext} from 'react';
import {ThemeProvider, useTheme} from '@emotion/react';
import {act, render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {DrawerBody, GlobalDrawer, useDrawer} from '@sentry/scraps/drawer';
import {useFormErrorMapper} from '@sentry/scraps/form/formErrorContext';
import {Link} from '@sentry/scraps/link';
import {closeModal, GlobalModal, openModal} from '@sentry/scraps/modal';
import {Pagination} from '@sentry/scraps/pagination';
import {ScrapsProvider} from '@sentry/scraps/provider';
import {darkTheme, lightTheme} from '@sentry/scraps/theme';
import {toast} from '@sentry/scraps/toast';

import {useDiagnostics} from '../diagnostics/context';

// jsdom does not implement pointer capture, which Sonner uses for swipe dismissal.
HTMLElement.prototype.setPointerCapture ??= jest.fn();

function wrapper({children}: React.PropsWithChildren) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

function OverlayButtons() {
  const {openDrawer} = useDrawer();
  return (
    <Fragment>
      <button onClick={() => openConfirmModal({message: 'Delete it?'})}>Confirm</button>
      <button onClick={() => toast.success('Saved')}>Toast</button>
      <button
        onClick={() =>
          openDrawer(() => <DrawerBody>Drawer content</DrawerBody>, {
            ariaLabel: 'Details',
          })
        }
      >
        Drawer
      </button>
    </Fragment>
  );
}

function flushTimers() {
  return act(() => new Promise(resolve => setTimeout(resolve, 0)));
}

beforeAll(() => {
  jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
});

afterEach(() => {
  act(() => {
    closeModal();
    void toast.dismiss();
  });
});

afterAll(() => {
  jest.restoreAllMocks();
});

describe('ScrapsProvider', () => {
  it('renders modals, toasts, and drawers', async () => {
    render(
      <ScrapsProvider>
        <OverlayButtons />
      </ScrapsProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(await screen.findByRole('dialog')).toHaveTextContent('Delete it?');
    act(() => closeModal());

    await userEvent.click(screen.getByRole('button', {name: 'Toast'}));
    expect(await screen.findByText('Saved')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
    expect(await screen.findByText('Drawer content')).toBeInTheDocument();
  });

  it('sets the theme on <html> and restores it on unmount', () => {
    document.documentElement.setAttribute('data-color-scheme', 'light');
    function ThemeType() {
      return <span>{useTheme().type}</span>;
    }
    const {unmount} = render(
      <ScrapsProvider colorScheme="dark" dark="ash">
        <ThemeType />
      </ScrapsProvider>
    );

    expect(screen.getByText('dark')).toBeInTheDocument();
    const root = document.documentElement;
    expect(root).toHaveAttribute('data-color-scheme', 'dark');
    expect(root).toHaveAttribute('data-theme-dark', 'ash');
    expect(root).toHaveAttribute('data-theme-light', 'default');

    unmount();
    expect(root).toHaveAttribute('data-color-scheme', 'light');
    expect(root).not.toHaveAttribute('data-theme-dark');
    expect(root).not.toHaveAttribute('data-theme-light');
    root.removeAttribute('data-color-scheme');
  });

  it('passes router behavior to Link and Pagination', async () => {
    const onCursor = jest.fn();
    function RouterLink({to, ...props}: React.ComponentProps<'a'> & {to: unknown}) {
      return <a {...props} href={`/router${String(to)}`} />;
    }
    render(
      <ScrapsProvider
        link={{component: RouterLink, behavior: props => props}}
        onCursor={onCursor}
      >
        <Link to="/issues/">Issues</Link>
        <Pagination next={{cursor: 'next-page'}} />
      </ScrapsProvider>
    );

    expect(screen.getByRole('link', {name: 'Issues'})).toHaveAttribute(
      'href',
      '/router/issues/'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Next'}));
    expect(onCursor).toHaveBeenCalledWith('next-page', 1);
  });

  it('closes drawers when the location pathname changes', async () => {
    const {rerender} = render(
      <ScrapsProvider location={{pathname: '/first/', query: {}}}>
        <OverlayButtons />
      </ScrapsProvider>
    );
    await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
    expect(await screen.findByText('Drawer content')).toBeInTheDocument();

    rerender(
      <ScrapsProvider location={{pathname: '/second/', query: {}}}>
        <OverlayButtons />
      </ScrapsProvider>
    );
    await waitFor(() =>
      expect(screen.queryByText('Drawer content')).not.toBeInTheDocument()
    );
  });

  it('passes translation, diagnostics, and form errors to components', async () => {
    const translation = {t: (text: string) => `[${text}]`, tct: (text: string) => text};
    const diagnostics = {captureException: jest.fn(), logger: {error: jest.fn()}};
    const formError = jest.fn(() => ({message: 'Mapped'}));
    function ReadContexts() {
      const {captureException} = useDiagnostics();
      const mapError = useFormErrorMapper();
      return (
        <button
          onClick={() => {
            captureException(new Error('Failed'));
            mapError(new Error('Invalid'), {}, 'Fallback');
          }}
        >
          Report
        </button>
      );
    }
    render(
      <ScrapsProvider
        translation={translation}
        diagnostics={diagnostics}
        formError={formError}
      >
        <ReadContexts />
        <OverlayButtons />
      </ScrapsProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Report'}));
    expect(diagnostics.captureException).toHaveBeenCalledWith(new Error('Failed'));
    expect(formError).toHaveBeenCalledWith(new Error('Invalid'), {}, 'Fallback');

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(await screen.findByRole('button', {name: '[Confirm]'})).toBeInTheDocument();
  });

  it('wraps modal and drawer content in the overlay boundaries', async () => {
    function ModalBoundary({children}: React.PropsWithChildren) {
      return <div data-test-id="modal-boundary">{children}</div>;
    }
    function DrawerBoundary({children}: React.PropsWithChildren) {
      return <div data-test-id="drawer-boundary">{children}</div>;
    }
    render(
      <ScrapsProvider
        overlay={{
          modal: {boundaryComponent: ModalBoundary},
          drawer: {boundaryComponent: DrawerBoundary},
        }}
      >
        <OverlayButtons />
      </ScrapsProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
    expect(await screen.findByTestId('drawer-boundary')).toHaveTextContent(
      'Drawer content'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(await screen.findByTestId('modal-boundary')).toHaveTextContent('Delete it?');
  });

  it('lets the app mount the modal and drawer hosts below its own providers', async () => {
    const AppContext = createContext('outside the app');
    function AppValue() {
      return <span>{useContext(AppContext)}</span>;
    }
    function OpenOverlays() {
      const {openDrawer} = useDrawer();
      return (
        <Fragment>
          <button onClick={() => openModal(() => <AppValue />)}>Modal</button>
          <button onClick={() => openDrawer(() => <AppValue />, {ariaLabel: 'Details'})}>
            Drawer
          </button>
        </Fragment>
      );
    }
    render(
      <ScrapsProvider hosts={{drawer: false, modal: false}}>
        <AppContext value="inside the app">
          <GlobalDrawer>
            <OpenOverlays />
            <GlobalModal />
          </GlobalDrawer>
        </AppContext>
      </ScrapsProvider>
    );

    await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
    expect(await screen.findByText('inside the app')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Modal'}));
    expect(await screen.findByRole('dialog')).toHaveTextContent('inside the app');
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
  });

  it('leaves the theme to the app when theme is false', () => {
    function ThemeType() {
      return <span>{useTheme().type}</span>;
    }
    render(
      <ThemeProvider theme={darkTheme}>
        <ScrapsProvider theme={false} colorScheme="light">
          <ThemeType />
        </ScrapsProvider>
      </ThemeProvider>
    );

    expect(screen.getByText('dark')).toBeInTheDocument();
    expect(document.documentElement).not.toHaveAttribute('data-color-scheme');
  });

  describe('in development', () => {
    const originalNodeEnv = process.env.NODE_ENV;
    let warn: jest.SpyInstance;

    beforeEach(() => {
      process.env.NODE_ENV = 'development';
      warn = jest.spyOn(console, 'warn').mockImplementation(() => {});
    });

    afterEach(() => {
      process.env.NODE_ENV = originalNodeEnv;
      warn.mockRestore();
    });

    it('does not warn when the provider is mounted', async () => {
      render(
        <ScrapsProvider>
          <OverlayButtons />
        </ScrapsProvider>
      );

      // The open modal hides the rest of the page, so open it last.
      await userEvent.click(screen.getByRole('button', {name: 'Toast'}));
      await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
      await flushTimers();

      expect(warn).not.toHaveBeenCalled();
    });

    it('warns once per API when the provider is missing', async () => {
      render(<OverlayButtons />, {wrapper});

      for (const name of ['Confirm', 'Toast', 'Drawer', 'Confirm', 'Toast', 'Drawer']) {
        await userEvent.click(screen.getByRole('button', {name}));
      }
      await flushTimers();

      const messages = warn.mock.calls.map(([message]) => message);
      expect(messages).toHaveLength(3);
      expect(messages).toEqual(
        expect.arrayContaining([
          expect.stringContaining('openModal() did nothing because no <GlobalModal>'),
          expect.stringContaining('toast() did nothing because no <ToastProvider>'),
          expect.stringContaining('useDrawer().openDrawer() did nothing'),
        ])
      );
    });
  });
});
