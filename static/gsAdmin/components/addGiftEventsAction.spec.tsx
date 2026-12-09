import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {renderGlobalModal, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {DataCategory, DataCategoryExact} from 'sentry/types/core';

import {AddGiftEventsAction} from 'admin/components/addGiftEventsAction';
import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';
import {BILLED_DATA_CATEGORY_INFO} from 'getsentry/constants';
import {getCategoryInfoFromPlural} from 'getsentry/utils/dataCategory';

describe('AddGiftEventsAction', () => {
  const mockOrg = OrganizationFixture();
  const mockSub = SubscriptionFixture({organization: mockOrg, plan: 'am3_f'});
  let categoryOverride: DataCategory | undefined;
  let nameOverride: string | undefined;
  const triggerGiftModal = () => {
    const billedCategoryInfo = categoryOverride
      ? getCategoryInfoFromPlural(categoryOverride)
      : BILLED_DATA_CATEGORY_INFO[DataCategoryExact.SPAN];
    openAdminConfirmModal({
      disableConfirmButton: true,
      renderModalSpecificContent: deps => (
        <AddGiftEventsAction
          subscription={mockSub}
          dataCategory={categoryOverride ?? DataCategory.SPANS}
          billedCategoryInfo={billedCategoryInfo}
          {...deps}
        />
      ),
    });
  };

  function getInput() {
    return screen.getByRole('textbox', {
      name:
        nameOverride ??
        'How many spans in multiples of 100,000s? (50 is 5,000,000 spans)',
    });
  }

  async function setNumEvents(numEvents: string) {
    await userEvent.clear(getInput());
    await userEvent.type(getInput(), numEvents);
  }

  beforeEach(() => {
    categoryOverride = undefined;
    nameOverride = undefined;
  });

  it('renders product of input and gifting multiple', async () => {
    triggerGiftModal();
    renderGlobalModal();

    const input = getInput();

    await setNumEvents('1');
    expect(input).toHaveValue('1');
    expect(input).toHaveAccessibleDescription('Total: 100,000');

    await setNumEvents('1,000');
    expect(input).toHaveValue('1,000');
    expect(input).toHaveAccessibleDescription('Total: 100,000,000');
  });

  it.each(['0', '-5', '10,', '5.', '1.5', '1,5', 'abc'])(
    'renders a zero total and disables confirm button when %s is entered',
    async numEvents => {
      triggerGiftModal();
      renderGlobalModal();

      await setNumEvents(numEvents);

      expect(getInput()).toHaveValue(numEvents);
      expect(getInput()).toHaveAccessibleDescription('Total: 0');
      expect(screen.getByRole('button', {name: 'Confirm'})).toBeDisabled();
    }
  );

  it('enables confirm button when a number is entered', async () => {
    triggerGiftModal();
    renderGlobalModal();

    await setNumEvents('5');

    expect(screen.getByRole('button', {name: 'Confirm'})).toBeEnabled();
  });

  it('disables confirm button when the number is cleared', async () => {
    triggerGiftModal();
    renderGlobalModal();

    await setNumEvents('5');
    await userEvent.clear(getInput());

    expect(screen.getByRole('button', {name: 'Confirm'})).toBeDisabled();
  });

  it('keeps confirm button disabled when the ticket URL is blurred without a number', async () => {
    triggerGiftModal();
    renderGlobalModal();

    await userEvent.click(screen.getByRole('textbox', {name: 'TicketURL'}));
    await userEvent.click(screen.getByRole('textbox', {name: 'Notes'}));

    expect(screen.getByRole('button', {name: 'Confirm'})).toBeDisabled();
  });

  it('reads thousands separators and surrounding spaces in a pasted number', async () => {
    triggerGiftModal();
    renderGlobalModal();

    await userEvent.click(getInput());
    await userEvent.paste(' 1,000 ');

    expect(getInput()).toHaveAccessibleDescription('Total: 100,000,000');
  });

  it('allows gifts of any size', async () => {
    triggerGiftModal();
    renderGlobalModal();

    const input = getInput();

    await setNumEvents('50000');
    expect(input).toHaveValue('50000');
    expect(input).toHaveAccessibleDescription('Total: 5,000,000,000');
  });

  it('renders label and help text with hours for continuous profiling categories', async () => {
    categoryOverride = DataCategory.PROFILE_DURATION;
    nameOverride = 'How many profile hours?';
    triggerGiftModal();
    renderGlobalModal();
    expect(screen.getByText('How many profile hours?')).toBeInTheDocument();

    const input = getInput();

    await setNumEvents('1');
    expect(input).toHaveValue('1');
    expect(input).toHaveAccessibleDescription('Total: 1 hour');
  });

  it('renders label and help text with GB for byte categories', async () => {
    categoryOverride = DataCategory.ATTACHMENTS;
    nameOverride = 'How many attachments in GB?';
    triggerGiftModal();
    renderGlobalModal();
    expect(screen.getByText('How many attachments in GB?')).toBeInTheDocument();

    const input = getInput();

    await setNumEvents('1');
    expect(input).toHaveValue('1');
    expect(input).toHaveAccessibleDescription('Total: 1 GB');
  });
});
