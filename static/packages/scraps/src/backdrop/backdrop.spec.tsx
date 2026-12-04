import {Fragment, type ReactNode} from 'react';
import {ThemeProvider} from '@emotion/react';
import {render, screen, waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';

import {Backdrop} from '@sentry/scraps/backdrop';
import {GlobalDrawer, useDrawer} from '@sentry/scraps/drawer';
import {closeModal, GlobalModal, openModal} from '@sentry/scraps/modal';
import {lightTheme} from '@sentry/scraps/theme';

function Wrapper({children}: {children: ReactNode}) {
  return <ThemeProvider theme={lightTheme}>{children}</ThemeProvider>;
}

function DrawerWithModal() {
  const {openDrawer} = useDrawer();

  return (
    <button
      onClick={() =>
        openDrawer(
          () => (
            <button
              onClick={() =>
                openModal(({Body}) => <Body>Modal content</Body>, {
                  backdrop: {zIndex: 'modal', 'data-test-id': 'modal-backdrop-layer'},
                })
              }
            >
              Open modal
            </button>
          ),
          {ariaLabel: 'Drawer'}
        )
      }
    >
      Open drawer
    </button>
  );
}

const DIM = 'rgba(0, 0, 12, 0.25)';
const CLEAR = 'rgba(0, 0, 12, 0)';

describe('Backdrop', () => {
  afterEach(() => {
    closeModal();
    jest.restoreAllMocks();
  });

  it('dims the page', async () => {
    render(<Backdrop zIndex="modal" data-test-id="backdrop" />, {wrapper: Wrapper});

    await waitFor(() =>
      expect(screen.getByTestId('backdrop')).toHaveStyle({backgroundColor: DIM})
    );
  });

  it('dims the page only once when backdrops stack', async () => {
    const {rerender} = render(<Backdrop zIndex="drawer" data-test-id="lower" />, {
      wrapper: Wrapper,
    });
    rerender(
      <Fragment>
        <Backdrop zIndex="drawer" data-test-id="lower" />
        <Backdrop zIndex="modal" data-test-id="upper" />
      </Fragment>
    );

    await waitFor(() => {
      expect(screen.getByTestId('lower')).toHaveStyle({backgroundColor: CLEAR});
      expect(screen.getByTestId('upper')).toHaveStyle({backgroundColor: DIM});
    });
  });

  it('dims the page with the lower backdrop again when the upper one closes', async () => {
    const {rerender} = render(<Backdrop zIndex="drawer" data-test-id="lower" />, {
      wrapper: Wrapper,
    });
    rerender(
      <Fragment>
        <Backdrop zIndex="drawer" data-test-id="lower" />
        <Backdrop zIndex="modal" data-test-id="upper" />
      </Fragment>
    );
    await waitFor(() =>
      expect(screen.getByTestId('lower')).toHaveStyle({backgroundColor: CLEAR})
    );
    rerender(<Backdrop zIndex="drawer" data-test-id="lower" />);

    await waitFor(() =>
      expect(screen.getByTestId('lower')).toHaveStyle({backgroundColor: DIM})
    );
  });

  it('dims the page once for a modal opened from a drawer', async () => {
    jest.spyOn(window, 'scrollTo').mockImplementation(() => {});
    render(
      <Fragment>
        <GlobalDrawer>
          <DrawerWithModal />
        </GlobalDrawer>
        <GlobalModal />
      </Fragment>,
      {wrapper: Wrapper}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Open drawer'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Open modal'}));

    await waitFor(() =>
      expect(screen.getByTestId('modal-backdrop-layer')).toHaveStyle({
        backgroundColor: DIM,
      })
    );
    await waitFor(() =>
      // oxlint-disable-next-line testing-library/no-node-access -- The drawer backdrop has no accessible role or test id.
      expect(document.querySelector('[data-drawer-backdrop]')).toHaveStyle({
        backgroundColor: CLEAR,
      })
    );
  });
});
