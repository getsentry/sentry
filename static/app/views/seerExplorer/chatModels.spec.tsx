import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerChatModelsFixture} from 'sentry-fixture/seerChatModels';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {type ChatModelSelection, useChatModelSelection} from './chatModels';
import {
  SeerExplorerChatStateProvider,
  useSeerExplorerChatDispatch,
} from './seerExplorerChatStateContext';
import type {SeerExplorerRunId} from './types';

const SONNET_MEDIUM = {model: 'sonnet-5.5', reasoning_effort: 'medium'} as const;
const OPUS_HIGH = {model: 'opus-5.5', reasoning_effort: 'high'} as const;
const HAIKU_LOW = {model: 'haiku-5.5', reasoning_effort: 'low'} as const;

describe('useChatModelSelection', () => {
  const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
  const url = `/organizations/${organization.slug}/seer/chat-model-selection/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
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

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: null,
          runIsChat: undefined,
          runSelection: undefined,
          runSelectionReplaced: undefined,
        }),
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
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: undefined,
        }),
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
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: HAIKU_LOW,
          runSelectionReplaced: undefined,
        }),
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
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: undefined,
        }),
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

  it('applies a pick in an open chat before the picks load', async () => {
    MockApiClient.addMockResponse({url, statusCode: 500});
    MockApiClient.addMockResponse({url, method: 'PUT', statusCode: 500});

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: HAIKU_LOW,
          runSelectionReplaced: undefined,
        }),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );
    await waitFor(() => expect(result.current?.models).not.toHaveLength(0));

    act(() => result.current?.setSelection(OPUS_HIGH));

    expect(result.current?.selection).toEqual(OPUS_HIGH);
  });

  it('keeps the pick for the chat when storing it fails', async () => {
    jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url,
      body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
    });
    MockApiClient.addMockResponse({url, method: 'PUT', statusCode: 500});

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: HAIKU_LOW,
          runSelectionReplaced: undefined,
        }),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );
    await waitFor(() => expect(result.current?.defaultSelection).toBeDefined());

    act(() => result.current?.setSelection(OPUS_HIGH));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Failed to save your model pick for new chats'
      )
    );
    expect(result.current?.selection).toEqual(OPUS_HIGH);
  });

  describe('when the chat on screen changes', () => {
    interface ChatOnScreen {
      runId: SeerExplorerRunId | null;
      runSelection: ChatModelSelection | undefined;
    }

    function useSelectionAndDispatch({runId, runSelection}: ChatOnScreen) {
      return {
        selection: useChatModelSelection({
          runId,
          runIsChat: runId === null ? undefined : true,
          runSelection,
          runSelectionReplaced: undefined,
        }),
        dispatch: useSeerExplorerChatDispatch(),
      };
    }

    beforeEach(() => {
      MockApiClient.addMockResponse({
        url,
        body: {last_model_selection: null, default_model_selection: SONNET_MEDIUM},
      });
      MockApiClient.addMockResponse({
        url,
        method: 'PUT',
        body: {last_model_selection: OPUS_HIGH, default_model_selection: SONNET_MEDIUM},
      });
    });

    it('drops an unsent pick when the user opens another chat', async () => {
      const {result, rerender} = renderHookWithProviders<
        ReturnType<typeof useSelectionAndDispatch>,
        ChatOnScreen
      >(useSelectionAndDispatch, {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
        initialProps: {runId: 'run-1', runSelection: HAIKU_LOW},
      });
      await waitFor(() =>
        expect(result.current.selection?.defaultSelection).toBeDefined()
      );

      act(() => result.current.selection?.setSelection(OPUS_HIGH));
      act(() => result.current.dispatch({type: 'set run id', payload: 'run-2'}));
      rerender({runId: 'run-2', runSelection: SONNET_MEDIUM});

      expect(result.current.selection?.selection).toEqual(SONNET_MEDIUM);
    });

    it('keeps a pick made in a new chat once the server creates it', async () => {
      const {result, rerender} = renderHookWithProviders<
        ReturnType<typeof useSelectionAndDispatch>,
        ChatOnScreen
      >(useSelectionAndDispatch, {
        organization,
        additionalWrapper: SeerExplorerChatStateProvider,
        initialProps: {runId: null, runSelection: undefined},
      });
      await waitFor(() =>
        expect(result.current.selection?.defaultSelection).toBeDefined()
      );

      act(() => result.current.selection?.setSelection(OPUS_HIGH));
      act(() => result.current.dispatch({type: 'set created run id', payload: 'run-9'}));
      rerender({runId: 'run-9', runSelection: undefined});

      expect(result.current.selection?.selection).toEqual(OPUS_HIGH);
    });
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

    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: 'run-1',
          runIsChat: true,
          runSelection: OPUS_HIGH,
          runSelectionReplaced: undefined,
        }),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );

    expect(result.current?.selection).toBeUndefined();
    expect(result.current?.models).toEqual([]);
    await waitFor(() => expect(result.current?.selection).toEqual(OPUS_HIGH));
    expect(chatModels).toHaveBeenCalledTimes(1);
    expect(result.current?.models.map(model => model.alias)).toEqual(['opus-6']);
  });

  it("reports an open chat's model that replaced its retired one", async () => {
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
        }),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );

    await waitFor(() => expect(result.current?.selection).toEqual(OPUS_HIGH));
    expect(result.current?.replacedSelection).toEqual(OPUS_HIGH);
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
        }),
      {organization, additionalWrapper: SeerExplorerChatStateProvider}
    );

    expect(result.current).toBeNull();
  });

  it('is null without token-billed Seer', () => {
    const {result} = renderHookWithProviders(
      () =>
        useChatModelSelection({
          runId: null,
          runIsChat: undefined,
          runSelection: undefined,
          runSelectionReplaced: undefined,
        }),
      {
        organization: OrganizationFixture(),
        additionalWrapper: SeerExplorerChatStateProvider,
      }
    );

    expect(result.current).toBeNull();
  });
});
