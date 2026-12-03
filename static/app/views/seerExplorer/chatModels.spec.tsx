import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useChatModelSelection} from './chatModels';

describe('useChatModelSelection', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('shares a pick with every chat in the page', async () => {
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-model-selection/`,
      body: {model_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'}},
    });

    // A chat that remounts, or pops out into its own window, reads the selection anew.
    const {result} = renderHookWithProviders(
      () => [useChatModelSelection(), useChatModelSelection()] as const,
      {organization}
    );
    await waitFor(() => {
      expect(result.current[1]?.selection).toEqual({
        model: 'sonnet-5.5',
        reasoning_effort: 'medium',
      });
    });

    act(() => {
      result.current[0]?.setSelection({model: 'opus-5.5', reasoning_effort: 'high'});
    });

    await waitFor(() => {
      expect(result.current[1]?.selection).toEqual({
        model: 'opus-5.5',
        reasoning_effort: 'high',
      });
    });
  });

  it('is null without token-billed Seer', () => {
    const {result} = renderHookWithProviders(() => useChatModelSelection(), {
      organization: OrganizationFixture(),
    });

    expect(result.current).toBeNull();
  });
});
