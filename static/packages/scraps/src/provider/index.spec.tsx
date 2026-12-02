import type * as React from 'react';
import {Fragment} from 'react';
import {ThemeProvider} from '@emotion/react';
import {act, render, screen} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {openConfirmModal} from '@sentry/scraps/confirm';
import {DrawerBody, useDrawer} from '@sentry/scraps/drawer';
import {closeModal} from '@sentry/scraps/modal';
import {ScrapsProvider} from '@sentry/scraps/provider';
import {lightTheme} from '@sentry/scraps/theme';
import {toast} from '@sentry/scraps/toast';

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
      </ScrapsProvider>,
      {wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(await screen.findByRole('dialog')).toHaveTextContent('Delete it?');
    act(() => closeModal());

    await userEvent.click(screen.getByRole('button', {name: 'Toast'}));
    expect(await screen.findByText('Saved')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Drawer'}));
    expect(await screen.findByText('Drawer content')).toBeInTheDocument();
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
        </ScrapsProvider>,
        {wrapper}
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
