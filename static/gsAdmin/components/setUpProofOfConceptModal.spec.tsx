import {OrganizationFixture} from 'sentry-fixture/organization';

import {SubscriptionFixture} from 'getsentry-test/fixtures/subscription';
import {
  act,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {
  getProofOfConceptSteps,
  openSetUpProofOfConceptModal,
} from 'admin/components/setUpProofOfConceptModal';

describe('SetUpProofOfConceptModal', () => {
  const organization = OrganizationFixture();
  const subscription = SubscriptionFixture({organization, plan: 'am3_f', isFree: true});
  const customerUrl = `/customers/${organization.slug}/`;
  const membersUrl = `/_admin/customers/${organization.slug}/members/enable-restricted/`;

  function openPocModal(onSuccess = jest.fn()) {
    renderGlobalModal();
    act(() => openSetUpProofOfConceptModal({organization, subscription, onSuccess}));
    return onSuccess;
  }

  it('previews and applies product trials, then the enterprise trial, then members', async () => {
    const customerUpdate = MockApiClient.addMockResponse({
      url: customerUrl,
      method: 'PUT',
      body: {},
    });
    const enableMembers = MockApiClient.addMockResponse({
      url: membersUrl,
      method: 'POST',
      body: {},
    });
    const onSuccess = openPocModal();

    await userEvent.click(await screen.findByRole('checkbox', {name: 'Spans'}));

    const preview = screen.getByLabelText('Changes');
    expect(
      within(preview)
        .getAllByRole('listitem')
        .map(item => item.textContent)
    ).toEqual([
      'Start the Spans product trial',
      'Start a 28-day enterprise trial (includes SSO)',
      'Enable every member restricted by the member limit',
    ]);

    await userEvent.click(screen.getByRole('button', {name: 'Set Up'}));

    await waitFor(() => expect(onSuccess).toHaveBeenCalled());
    expect(customerUpdate).toHaveBeenNthCalledWith(
      1,
      customerUrl,
      expect.objectContaining({method: 'PUT', data: {startTrialSpans: true}})
    );
    expect(customerUpdate).toHaveBeenNthCalledWith(
      2,
      customerUrl,
      expect.objectContaining({
        method: 'PUT',
        data: {trialDays: 28, startEnterpriseTrial: true},
      })
    );
    expect(enableMembers).toHaveBeenCalledTimes(1);
  });

  it('stops at the first failed change and says what already happened', async () => {
    MockApiClient.addMockResponse({
      url: customerUrl,
      method: 'PUT',
      body: {},
      match: [MockApiClient.matchData({startTrialSpans: true})],
    });
    MockApiClient.addMockResponse({
      url: customerUrl,
      method: 'PUT',
      statusCode: 400,
      body: {detail: 'Cannot start trial on this account.'},
      match: [MockApiClient.matchData({startEnterpriseTrial: true})],
    });
    const enableMembers = MockApiClient.addMockResponse({
      url: membersUrl,
      method: 'POST',
      body: {},
    });
    openPocModal();

    await userEvent.click(await screen.findByRole('checkbox', {name: 'Spans'}));
    await userEvent.click(screen.getByRole('button', {name: 'Set Up'}));

    expect(
      await screen.findByText(/Stopped at: Start a 28-day enterprise trial/)
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Already done: Start the Spans product trial/)
    ).toBeInTheDocument();
    expect(enableMembers).not.toHaveBeenCalled();
  });

  it('describes replacing a running trial', () => {
    const trialing = SubscriptionFixture({
      organization,
      plan: 'am3_f',
      trialPlan: 'am3_t',
    });

    expect(
      getProofOfConceptSteps(
        trialing,
        {
          startEnterpriseTrial: true,
          trialDays: 14,
          productTrials: [],
          enableRestrictedMembers: false,
        },
        []
      ).map(step => step.label)
    ).toEqual(['Replace the running trial with a 14-day enterprise trial']);
  });
});
