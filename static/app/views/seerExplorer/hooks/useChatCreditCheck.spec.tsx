import {OrganizationFixture} from 'sentry-fixture/organization';

import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useChatCreditCheck} from './useChatCreditCheck';

describe('useChatCreditCheck', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
  const url = `/organizations/${organization.slug}/seer/credit-check/`;

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('checks a single-run reply against the run’s billing feature', async () => {
    const replyCheck = MockApiClient.addMockResponse({
      url,
      match: [
        MockApiClient.matchQuery({
          operation: 'autofix_single_run_reply',
          billing_feature: 4,
        }),
      ],
      body: {hasEnoughCredits: false, denialReason: 'not_enough_credits'},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: 4,
          enabled: true,
          featureId: 'autofix_single_run',
          isRestartPending: false,
          requestError: null,
          sessionData: null,
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.hasEnoughCredits).toBe(false));
    expect(result.current.showOutOfCreditsNotice).toBe(true);
    expect(result.current.chatDenialReason).toBe('not_enough_credits');
    expect(replyCheck).toHaveBeenCalled();
  });

  it('shows the notice for a refused single-run reply without a billing feature', () => {
    const creditCheck = MockApiClient.addMockResponse({url, body: {}});

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: null,
          enabled: true,
          featureId: 'autofix_single_run',
          isRestartPending: false,
          requestError: {isOutOfCredits: true, creditDenialReason: 'daily_cap_exceeded'},
          sessionData: null,
        }),
      {organization}
    );

    expect(creditCheck).not.toHaveBeenCalled();
    expect(result.current.hasEnoughCredits).toBe(true);
    expect(result.current.showOutOfCreditsNotice).toBe(true);
    expect(result.current.chatDenialReason).toBe('daily_cap_exceeded');
  });

  it('shows the notice when Seer stops a single-run reply without a billing feature', () => {
    const creditCheck = MockApiClient.addMockResponse({url, body: {}});

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: null,
          enabled: true,
          featureId: 'autofix_single_run',
          isRestartPending: false,
          requestError: null,
          sessionData: {
            blocks: [],
            status: 'error',
            updated_at: '2024-01-01T00:01:00Z',
            failure_reason: 'out_of_credits',
            credit_denial_reason: 'not_enough_credits',
          },
        }),
      {organization}
    );

    expect(creditCheck).not.toHaveBeenCalled();
    expect(result.current.hasEnoughCredits).toBe(true);
    expect(result.current.showOutOfCreditsNotice).toBe(true);
    expect(result.current.chatDenialReason).toBe('not_enough_credits');
  });
});
