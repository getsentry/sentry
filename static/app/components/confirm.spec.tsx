import {
  act,
  createEvent,
  fireEvent,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {Confirm} from '@sentry/scraps/confirm';

describe('Confirm', () => {
  beforeEach(() => {
    jest.useRealTimers();
  });

  it('renders', () => {
    const mock = jest.fn();
    render(
      <Confirm message="Are you sure?" onConfirm={mock}>
        <button>Confirm?</button>
      </Confirm>
    );
  });

  it('renders custom confirm button & callbacks work', async () => {
    const mock = jest.fn();
    render(
      <Confirm
        message="Are you sure?"
        onConfirm={mock}
        renderConfirmButton={({defaultOnClick}) => (
          <button data-test-id="confirm-btn" onClick={defaultOnClick}>
            Confirm Button
          </button>
        )}
      >
        <button data-test-id="trigger-btn">Confirm?</button>
      </Confirm>
    );
    renderGlobalModal();
    await userEvent.click(screen.getByTestId('trigger-btn'));

    const confirmBtn = screen.getByTestId('confirm-btn');
    expect(confirmBtn).toBeInTheDocument();

    expect(mock).not.toHaveBeenCalled();
    await userEvent.click(confirmBtn);
    expect(mock).toHaveBeenCalled();
  });
  it('renders custom cancel button & callbacks work', async () => {
    const mock = jest.fn();
    render(
      <Confirm
        message="Are you sure?"
        onCancel={mock}
        renderCancelButton={({defaultOnClick}) => (
          <button data-test-id="cancel-btn" onClick={defaultOnClick}>
            Cancel Button
          </button>
        )}
      >
        <button data-test-id="trigger-btn">Confirm?</button>
      </Confirm>
    );
    renderGlobalModal();
    await userEvent.click(screen.getByTestId('trigger-btn'));

    const cancelBtn = screen.getByTestId('cancel-btn');
    expect(cancelBtn).toBeInTheDocument();

    expect(mock).not.toHaveBeenCalled();
    await userEvent.click(cancelBtn);
    expect(mock).toHaveBeenCalled();
  });
  it('clicking action button opens Modal', async () => {
    const mock = jest.fn();
    render(
      <Confirm message="Are you sure?" onConfirm={mock}>
        <button>Confirm?</button>
      </Confirm>
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button'));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it.each([
    ['text', 'This removes all of its issues.'],
    ['an element', <strong key="message">This removes all of its issues.</strong>],
  ])('describes the focused button with a message that is %s', async (_, message) => {
    render(
      <Confirm message={message}>
        <button>Delete</button>
      </Confirm>
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    const confirmButton = screen.getByRole('button', {name: 'Confirm'});
    expect(confirmButton).toHaveFocus();
    expect(confirmButton).toHaveAccessibleDescription('This removes all of its issues.');
  });

  it('names the buttons after custom button text', async () => {
    render(
      <Confirm
        message="Are you sure?"
        confirmText={<span>Disconnect</span>}
        cancelText={<span>Keep it</span>}
        onConfirm={() => new Promise(() => {})}
      >
        <button>Open</button>
      </Confirm>
    );
    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Open'}));

    expect(screen.getByRole('button', {name: 'Keep it'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Disconnect'}));

    // The busy button hides its text, so it falls back to a generic name.
    expect(await screen.findByRole('button', {name: 'Confirm'})).toHaveAttribute(
      'aria-busy',
      'true'
    );
  });

  it('describes the cancel button, which has focus, when dangerous', async () => {
    render(
      <Confirm message="This removes all of its issues." isDangerous>
        <button>Delete</button>
      </Confirm>
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    const cancelButton = screen.getByRole('button', {name: 'Cancel'});
    expect(cancelButton).toHaveFocus();
    expect(cancelButton).toHaveAccessibleDescription('This removes all of its issues.');
  });

  it('describes the dialog when the focused button is custom', async () => {
    render(
      <Confirm
        message="This removes all of its issues."
        renderConfirmButton={() => <button>Custom</button>}
      >
        <button>Delete</button>
      </Confirm>
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Delete'}));

    expect(screen.getByRole('dialog')).toHaveAccessibleDescription(
      'This removes all of its issues.'
    );
  });

  it('clicks Confirm in modal and calls `onConfirm` callback', async () => {
    const mock = jest.fn();
    render(
      <Confirm message="Are you sure?" onConfirm={mock}>
        <button>Confirm?</button>
      </Confirm>
    );
    const {waitForModalToHide} = renderGlobalModal();

    expect(mock).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'Confirm?'}));

    // Click "Confirm" button, should be last button
    await userEvent.click(screen.getByText('Confirm'));
    await waitForModalToHide();

    expect(mock).toHaveBeenCalled();
    expect(mock.mock.calls).toHaveLength(1);
  });

  it('can stop propagation on the event', () => {
    const mock = jest.fn();
    render(
      <Confirm message="Are you sure?" onConfirm={mock} stopPropagation>
        <button>Confirm?</button>
      </Confirm>
    );

    expect(mock).not.toHaveBeenCalled();

    const button = screen.getByRole('button');
    const clickEvent = createEvent.click(button);
    clickEvent.stopPropagation = jest.fn();

    fireEvent(button, clickEvent);
    expect(clickEvent.stopPropagation).toHaveBeenCalled();
  });

  describe('async onConfirm', () => {
    it('should not close the modal until the promise is resolved', async () => {
      jest.useFakeTimers();
      const onConfirmAsync = jest.fn().mockImplementation(
        () =>
          new Promise(resolve => {
            setTimeout(resolve, 1000);
          })
      );

      render(
        <Confirm message="Are you sure?" onConfirm={onConfirmAsync}>
          <button>Confirm?</button>
        </Confirm>
      );
      renderGlobalModal();

      await userEvent.click(screen.getByRole('button', {name: 'Confirm?'}), {
        delay: null,
      });

      await screen.findByRole('dialog');

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}), {delay: null});

      // Should keep modal in view until the promise is resolved
      expect(onConfirmAsync).toHaveBeenCalled();
      expect(screen.getByRole('dialog')).toBeInTheDocument();

      act(() => jest.runAllTimers());

      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });
    });

    it('displays an error message if the promise is rejected', async () => {
      jest.useFakeTimers();
      const onConfirmAsync = jest.fn().mockImplementation(
        () =>
          new Promise((_, reject) => {
            setTimeout(reject, 1000);
          })
      );

      render(
        <Confirm message="Are you sure?" onConfirm={onConfirmAsync}>
          <button>Confirm?</button>
        </Confirm>
      );
      renderGlobalModal();

      await userEvent.click(screen.getByRole('button', {name: 'Confirm?'}), {
        delay: null,
      });

      await screen.findByRole('dialog');

      await userEvent.click(screen.getByRole('button', {name: 'Confirm'}), {delay: null});

      // Should keep modal in view until the promise is resolved
      expect(onConfirmAsync).toHaveBeenCalled();
      expect(screen.getByRole('dialog')).toBeInTheDocument();

      act(() => jest.runAllTimers());

      // Should show error message and not close the modal
      await screen.findByText(/something went wrong/i);
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Confirm'})).toBeEnabled();
    });
  });
});
