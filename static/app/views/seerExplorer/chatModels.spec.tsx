import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {useChatModelSelection} from './chatModels';
import {SeerExplorerChatStateProvider} from './seerExplorerChatStateContext';

const SONNET_MEDIUM = {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const;
const OPUS_HIGH = {model: 'opus-5.5', reasoning_effort: 'high'} as const;
const HAIKU_LOW = {model: 'haiku-5.5', reasoning_effort: 'low'} as const;

describe('useChatModelSelection', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
  const url = `/organizations/${organization.slug}/seer/chat-model-selection/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
  });

  it('starts a new chat on the default and follows it without a last pick', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () => useChatModelSelection({runId: null, runSelection: undefined}),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );

    await waitFor(() => expect(result.current?.selection).toEqual(SONNET_MEDIUM));
    expect(result.current?.followsDefault).toBe(true);
    expect(result.current?.defaultSelection).toEqual(SONNET_MEDIUM);
  });

  it("shows an open chat's own model instead of the last pick", async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () => useChatModelSelection({runId: 'run-1', runSelection: OPUS_HIGH}),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );

    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());
    expect(result.current?.selection).toEqual(OPUS_HIGH);
    expect(result.current?.followsDefault).toBe(false);
  });

  it('stores a hand pick and applies it to the chat', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });
    const store = MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      body: {last_model_selection: OPUS_HIGH, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () => useChatModelSelection({runId: 'run-1', runSelection: HAIKU_LOW}),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );
    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());

    act(() => result.current?.setSelection(OPUS_HIGH));

    expect(result.current?.selection).toEqual(OPUS_HIGH);
    expect(result.current?.followsDefault).toBe(false);
    await waitFor(() =>
      expect(store).toHaveBeenCalledWith(
        url,
        expect.objectContaining({data: {model_selection: OPUS_HIGH}})
      )
    );
  });

  it('picking the default clears the last pick and applies the default', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
    });
    const store = MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () => useChatModelSelection({runId: 'run-1', runSelection: OPUS_HIGH}),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );
    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());

    act(() => result.current?.setSelection(null));

    expect(result.current?.selection).toEqual(SONNET_MEDIUM);
    expect(result.current?.followsDefault).toBe(true);
    await waitFor(() =>
      expect(store).toHaveBeenCalledWith(
        url,
        expect.objectContaining({data: {model_selection: null}})
      )
    );
  });

  it('is null without token-billed Seer', () => {
    const {result} = renderHookWithProviders(
      () => useChatModelSelection({runId: null, runSelection: undefined}),
      {
        organization: OrganizationFixture(),
        additionalWrapper: SeerExplorerChatStateProvider,
      }
    );

    expect(result.current).toBeNull();
  });
});
