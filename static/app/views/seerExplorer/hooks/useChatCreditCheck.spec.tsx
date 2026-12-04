import {QueryClientProvider} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useChatCreditCheck} from './useChatCreditCheck';

describe('useChatCreditCheck', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
  const url = `/organizations/${organization.slug}/seer/credit-check/`;

  afterEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('blocks a chat message the org cannot afford', async () => {
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
      body: {hasEnoughCredits: false, denialReason: 'not_enough_credits'},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: null,
          enabled: true,
          featureId: null,
          isRestartPending: false,
          requestError: null,
          sessionData: null,
        }),
      {organization}
    );

    await waitFor(() => expect(result.current.hasEnoughCredits).toBe(false));
    expect(result.current.isChatOutOfCredits).toBe(true);
    expect(result.current.chatDenialReason).toBe('not_enough_credits');
  });

  it('does not check credits when disabled', () => {
    const creditCheck = MockApiClient.addMockResponse({
      url,
      body: {hasEnoughCredits: false},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: null,
          enabled: false,
          featureId: null,
          isRestartPending: false,
          requestError: null,
          sessionData: null,
        }),
      {organization}
    );

    expect(creditCheck).not.toHaveBeenCalled();
    expect(result.current.hasEnoughCredits).toBe(true);
    expect(result.current.isChatOutOfCredits).toBe(false);
  });

  it('checks a pending restart as a new run', async () => {
    const chatCheck = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
      body: {hasEnoughCredits: true},
    });
    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({operation: 'autofix_single_run'})],
      body: {hasEnoughCredits: false, denialReason: 'daily_cap_exceeded'},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatCreditCheck({
          billingFeature: null,
          enabled: true,
          featureId: 'autofix_single_run',
          isRestartPending: true,
          requestError: null,
          sessionData: null,
        }),
      {
        organization: OrganizationFixture({
          features: ['token-billed-seer-enabled', 'autofix-single-run'],
        }),
      }
    );

    await waitFor(() => expect(result.current.hasEnoughCredits).toBe(false));
    expect(result.current.isChatOutOfCredits).toBe(true);
    expect(result.current.chatDenialReason).toBe('daily_cap_exceeded');
    expect(chatCheck).not.toHaveBeenCalled();
  });

  it('rechecks after a send is refused for credits', async () => {
    const firstCheck = MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
      body: {hasEnoughCredits: true},
    });
    const options: Parameters<typeof useChatCreditCheck>[0] = {
      billingFeature: null,
      enabled: true,
      featureId: null,
      isRestartPending: false,
      requestError: null,
      sessionData: null,
    };
    // The default wrapper makes a new query client on each render, which would drop
    // the check this test watches.
    const queryClient = makeTestQueryClient();
    const {result, rerender} = renderHookWithProviders(useChatCreditCheck, {
      initialProps: options,
      organization,
      additionalWrapper: ({children}) => (
        <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
      ),
    });
    await waitFor(() => expect(firstCheck).toHaveBeenCalledTimes(1));

    MockApiClient.addMockResponse({
      url,
      match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
      body: {hasEnoughCredits: false},
    });
    rerender({...options, requestError: {isOutOfCredits: true}});

    await waitFor(() => expect(result.current.hasEnoughCredits).toBe(false));
    expect(result.current.isChatOutOfCredits).toBe(true);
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
    expect(result.current.isChatOutOfCredits).toBe(true);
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
    expect(result.current.isChatOutOfCredits).toBe(true);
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
    expect(result.current.isChatOutOfCredits).toBe(true);
    expect(result.current.chatDenialReason).toBe('not_enough_credits');
  });
});
