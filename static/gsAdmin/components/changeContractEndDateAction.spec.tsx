import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {closeModal} from '@sentry/scraps/modal';

import {ChangeContractEndDateAction} from 'admin/components/changeContractEndDateAction';

describe('ChangeContractEndDateAction', () => {
  const onAction = jest.fn();
  const contractPeriodEnd = '2024-04-01';

  beforeEach(() => {
    closeModal();
    jest.clearAllMocks();
  });

  it('submits updated contract end date', async () => {
    onAction.mockResolvedValue(undefined);

    render(
      <ChangeContractEndDateAction
        contractPeriodEnd={contractPeriodEnd}
        onAction={onAction}
      />
    );
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: /2024/}));

    const endDateInput = await screen.findByLabelText('End Date');
    await userEvent.click(endDateInput);
    await userEvent.keyboard('{Control>}a{/Control}');
    await userEvent.keyboard('2024-06-15');

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() =>
      expect(onAction).toHaveBeenCalledWith({contractPeriodEnd: '2024-06-15'})
    );
    expect(screen.queryByLabelText('Start Date')).not.toBeInTheDocument();
  });

  it('submits an updated contract start date', async () => {
    onAction.mockResolvedValue(undefined);

    render(
      <ChangeContractEndDateAction
        contractPeriodStart="2023-04-02"
        contractPeriodEnd={contractPeriodEnd}
        onAction={onAction}
      />
    );
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: /2024/}));

    const startDateInput = await screen.findByLabelText('Start Date');
    await userEvent.click(startDateInput);
    await userEvent.keyboard('{Control>}a{/Control}');
    await userEvent.keyboard('2023-03-20');

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() =>
      expect(onAction).toHaveBeenCalledWith({
        contractPeriodStart: '2023-03-20',
        contractPeriodEnd,
      })
    );
  });

  it('leaves out an unchanged start date', async () => {
    onAction.mockResolvedValue(undefined);

    render(
      <ChangeContractEndDateAction
        contractPeriodStart="2023-04-02"
        contractPeriodEnd={contractPeriodEnd}
        onAction={onAction}
      />
    );
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: /2024/}));

    const endDateInput = await screen.findByLabelText('End Date');
    await userEvent.click(endDateInput);
    await userEvent.keyboard('{Control>}a{/Control}');
    await userEvent.keyboard('2024-03-15');

    await userEvent.click(screen.getByRole('button', {name: 'Submit'}));

    await waitForModalToHide();

    await waitFor(() =>
      expect(onAction).toHaveBeenCalledWith({contractPeriodEnd: '2024-03-15'})
    );
  });
});
