import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {DropdownActions} from './dropdownActions';

describe('DropdownActions', () => {
  it('selecting an action calls onAction', async () => {
    const cb = jest.fn();
    render(
      <DropdownActions
        label="Trigger"
        actions={[{disabled: false, key: 'first', name: 'Option', onAction: cb}]}
      />
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Trigger'}));
    const option = screen.getByRole('option', {name: 'Option'});
    await userEvent.click(option);
    expect(cb).toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('confirming an action calls onConfirm', async () => {
    const onConfirm = jest.fn();
    render(
      <DropdownActions
        label="Trigger"
        actions={[{key: 'first', name: 'Option', help: 'Does the thing', onConfirm}]}
      />
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Trigger'}));
    await userEvent.click(screen.getByRole('option', {name: 'Option'}));

    const modal = await screen.findByRole('dialog', {name: 'Option'});
    expect(modal).toHaveTextContent('Does the thing');
    expect(onConfirm).not.toHaveBeenCalled();

    await userEvent.type(screen.getByRole('textbox', {name: 'Notes'}), 'a note');
    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    await waitFor(() => expect(onConfirm).toHaveBeenCalledWith({notes: 'a note'}));
  });

  it('disabled actions cannot be selected', async () => {
    const cb = jest.fn();
    render(
      <DropdownActions
        label="Trigger"
        actions={[{disabled: true, key: 'first', name: 'Disabled Option', onAction: cb}]}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Trigger'}));
    const option = screen.getByRole('option', {name: 'Disabled Option'});
    expect(option).toHaveAttribute('aria-disabled', 'true');
    await userEvent.click(option);
    expect(cb).not.toHaveBeenCalled();
  });
});
