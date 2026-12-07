import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerChatModelsFixture} from 'sentry-fixture/seerChatModels';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {useChatModelSelection} from './chatModels';

const SONNET_MEDIUM = {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const;
const OPUS_HIGH = {model: 'opus-5.5', reasoning_effort: 'high'} as const;
const HAIKU_LOW = {model: 'haiku-5.5', reasoning_effort: 'low'} as const;
const NEW_CHAT = {
  runId: null,
  runIsChat: undefined,
  runSelection: undefined,
  runSelectionReplaced: undefined,
  isSending: false,
} as const;

describe('useChatModelSelection', () => {
  const organization = OrganizationFixture({
    features: ['token-billed-seer-enabled', 'seer-chat-model-selection'],
  });
  const url = `/organizations/${organization.slug}/seer/chat-model-selection/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture(),
    });
  });

  it('starts a new chat on the default and follows it without a last pick', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });

    await waitFor(() => expect(result.current?.selection).toEqual(SONNET_MEDIUM));
    expect(result.current?.sentSelection).toEqual(SONNET_MEDIUM);
    expect(result.current?.followsDefault).toBe(true);
    expect(result.current?.defaultSelection).toEqual(SONNET_MEDIUM);
    expect(result.current?.readOnly).toBe(false);
  });

  it("shows a started chat's own model read-only", async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: undefined,
          isSending: false,
        }),
      {organization}
    );

    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());
    expect(result.current?.selection).toEqual(OPUS_HIGH);
    expect(result.current?.sentSelection).toBeUndefined();
    expect(result.current?.followsDefault).toBe(false);
    expect(result.current?.readOnly).toBe(true);
  });

  it('stores a hand pick, which the new chat starts on', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });
    const store = MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      body: {last_model_selection: OPUS_HIGH, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });
    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());

    act(() => result.current?.setSelection(OPUS_HIGH));

    await waitFor(() => expect(result.current?.selection).toEqual(OPUS_HIGH));
    expect(result.current?.followsDefault).toBe(false);
    await waitFor(() =>
      expect(store).toHaveBeenCalledWith(
        url,
        expect.objectContaining({data: {model_selection: OPUS_HIGH}})
      )
    );
  });

  it('picking the default clears the last pick', async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
    });
    const store = MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });
    await waitFor(() => expect(result.current?.selection).toEqual(HAIKU_LOW));

    act(() => result.current?.setSelection(null));

    await waitFor(() => expect(result.current?.selection).toEqual(SONNET_MEDIUM));
    expect(result.current?.followsDefault).toBe(true);
    await waitFor(() =>
      expect(store).toHaveBeenCalledWith(
        url,
        expect.objectContaining({data: {model_selection: null}})
      )
    );
  });

  it('goes back to the stored pick when storing a pick fails', async () => {
    jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
    });
    MockApiClient.addMockResponse({url, method: 'PUT', statusCode: 500});

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });
    await waitFor(() => expect(result.current?.selection).toEqual(HAIKU_LOW));

    act(() => result.current?.setSelection(OPUS_HIGH));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Failed to save your model pick')
    );
    await waitFor(() => expect(result.current?.selection).toEqual(HAIKU_LOW));
  });

  it("keeps the latest pick while an earlier pick's store finishes", async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });
    MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      match: [MockApiClient.matchData({model_selection: OPUS_HIGH})],
      body: {last_model_selection: OPUS_HIGH, default_model_selection: SONNET_MEDIUM},
    });
    let storeHaiku!: () => void;
    const haikuStore = MockApiClient.addMockResponse({
      url,
      method: 'PUT',
      match: [MockApiClient.matchData({model_selection: HAIKU_LOW})],
      body: {last_model_selection: HAIKU_LOW, default_model_selection: SONNET_MEDIUM},
      asyncDelay: new Promise<void>(resolve => {
        storeHaiku = resolve;
      }),
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });
    await waitFor(() => expect(result.current?.selection).toEqual(SONNET_MEDIUM));

    act(() => {
      result.current?.setSelection(OPUS_HIGH);
      result.current?.setSelection(HAIKU_LOW);
    });

    await waitFor(() => expect(haikuStore).toHaveBeenCalled());
    expect(result.current?.sentSelection).toEqual(HAIKU_LOW);
    act(() => storeHaiku());
    await waitFor(() => expect(result.current?.sentSelection).toEqual(HAIKU_LOW));
  });

  it("locks a new chat's model once its first message is on its way", async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: OPUS_HIGH, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () => useChatModelSelection({...NEW_CHAT, isSending: true}),
      {organization}
    );

    await waitFor(() => expect(result.current?.selection).toEqual(OPUS_HIGH));
    expect(result.current?.readOnly).toBe(true);
  });

  it('shows nothing until the models load', async () => {
    const chatModels = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture({
        models: [
          {alias: 'opus-6', label: 'Opus 6', efforts: ['high'], default_effort: 'high'},
        ],
      }),
    });
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });

    expect(result.current?.selection).toBeUndefined();
    expect(result.current?.models).toEqual([]);
    await waitFor(() => expect(result.current?.selection).toEqual(SONNET_MEDIUM));
    expect(chatModels).toHaveBeenCalledTimes(1);
    expect(result.current?.models.map(model => model.alias)).toEqual(['opus-6']);
  });

  it('is null when chat offers no models', async () => {
    const chatModels = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: {models: [], default_selection: null},
    });
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: null},
    });

    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization,
    });

    await waitFor(() => expect(chatModels).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(result.current).toBeNull());
  });

  it("shows the model that replaced an open chat's retired one", async () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: true,
          isSending: false,
        }),
      {organization}
    );

    await waitFor(() => expect(result.current?.selection).toEqual(OPUS_HIGH));
    expect(result.current?.sentSelection).toEqual(OPUS_HIGH);
    expect(result.current?.readOnly).toBe(true);
  });

  it("sends the model that replaced an open chat's retired one without the rollout flag", () => {
    const chatModels = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerChatModelsFixture(),
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: true,
          isSending: false,
        }),
      {organization: OrganizationFixture({features: ['token-billed-seer-enabled']})}
    );

    expect(result.current?.sentSelection).toEqual(OPUS_HIGH);
    // The picker stays hidden.
    expect(result.current?.selection).toBeUndefined();
    expect(chatModels).not.toHaveBeenCalled();
  });

  it('is null for a chat Seer stored no model for', () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: null,
          runSelectionReplaced: undefined,
          isSending: false,
        }),
      {organization}
    );

    expect(result.current).toBeNull();
  });

  it('is null while the open run loads', () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: undefined,
          runSelection: undefined,
          runSelectionReplaced: undefined,
          isSending: false,
        }),
      {organization}
    );

    expect(result.current).toBeNull();
  });

  it('is null for an open run that is not a chat', () => {
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: false,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: undefined,
          isSending: false,
        }),
      {organization}
    );

    expect(result.current).toBeNull();
  });

  it.each([
    ['without token billing', []],
    ['with token billing but without the rollout flag', ['token-billed-seer-enabled']],
  ])('is null %s', (_, features) => {
    const {result} = renderHookWithProviders(() => useChatModelSelection(NEW_CHAT), {
      organization: OrganizationFixture({features}),
    });

    expect(result.current).toBeNull();
  });
});
