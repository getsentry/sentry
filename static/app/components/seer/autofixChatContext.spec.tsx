import {OrganizationFixture} from 'sentry-fixture/organization';
import {SeerModelsFixture} from 'sentry-fixture/seerModels';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {GlobalDrawer} from '@sentry/scraps/drawer';
import {
  PictureInPictureProvider,
  usePictureInPicture,
} from '@sentry/scraps/pictureInPicture';

import {SeerExplorerSidebarLayout} from 'sentry/views/seerExplorer/components/sidebar/seerExplorerSidebarLayout';
import {SeerExplorerChatStateProvider} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from 'sentry/views/seerExplorer/seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';

import {useAutofixChat} from './autofixChatContext';

/**
 * A button elsewhere in the app. It renders outside the chat, so it only sees
 * the provider mounted by `SeerExplorerContextProvider`.
 */
function AskSeerButton({query, newChat}: {query: string; newChat?: boolean}) {
  const {sendMessage} = useAutofixChat();
  return (
    <button
      type="button"
      disabled={!sendMessage}
      onClick={() => sendMessage?.(query, {newChat})}
    >
      ask-seer
    </button>
  );
}

/** Stands in for the dock menu's "Windowed" option. */
function PopOutButton() {
  const {requestPipWindow} = usePictureInPicture();
  return (
    <button type="button" onClick={() => requestPipWindow()}>
      pop-out
    </button>
  );
}

function tree(query: string, newChat?: boolean) {
  return (
    <SeerExplorerSessionsProvider>
      <SeerExplorerChatStateProvider>
        <PictureInPictureProvider>
          <GlobalDrawer>
            <SeerExplorerContextProvider>
              <SeerExplorerSidebarLayout>
                <div>main app content</div>
                <AskSeerButton query={query} newChat={newChat} />
                <PopOutButton />
              </SeerExplorerSidebarLayout>
            </SeerExplorerContextProvider>
          </GlobalDrawer>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
}

describe('AutofixChatProvider', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: ['seer-explorer'],
  });

  const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

  let postChat!: jest.Mock;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    localStorage.clear();

    // No session yet, so the explorer opens empty and auto-submits the query.
    MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
    postChat = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1},
    });
    MockApiClient.addMockResponse({
      url: `${chatUrl}1/`,
      method: 'GET',
      body: {
        billing_feature: 1,
        session: {run_id: 1, blocks: [], status: 'completed', updated_at: ''},
      },
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/runs/`,
      method: 'GET',
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/integrations/`,
      method: 'GET',
      body: [],
    });
  });

  it('opens the explorer and submits the message from outside the chat', async () => {
    render(tree('Why is this issue spiking?'), {organization});

    expect(await screen.findByText('main app content')).toBeInTheDocument();
    // Nothing is open yet, so nothing has been sent.
    expect(postChat).not.toHaveBeenCalled();

    await userEvent.click(screen.getByRole('button', {name: 'ask-seer'}));

    expect(await screen.findByTestId('seer-explorer-input')).toBeInTheDocument();
    await waitFor(() => {
      expect(postChat).toHaveBeenCalledWith(
        chatUrl,
        expect.objectContaining({
          method: 'POST',
          data: expect.objectContaining({
            query: 'Why is this issue spiking?',
            referrer: 'autofix',
          }),
        })
      );
    });
  });

  it('adds to the run already in progress by default', async () => {
    // The chat state restores its run id from session storage on mount, which is
    // what makes this an open conversation rather than a fresh one.
    sessionStorage.setItem('seer-explorer-run-id', '7');
    MockApiClient.addMockResponse({
      url: `${chatUrl}7/`,
      method: 'GET',
      body: {
        billing_feature: 1,
        session: {run_id: 7, blocks: [], status: 'completed', updated_at: ''},
      },
    });
    const postExisting = MockApiClient.addMockResponse({
      url: `${chatUrl}7/`,
      method: 'POST',
      body: {run_id: 7},
    });

    render(tree('Follow up on that'), {organization});
    await userEvent.click(await screen.findByRole('button', {name: 'ask-seer'}));

    await waitFor(() => {
      expect(postExisting).toHaveBeenCalledWith(
        `${chatUrl}7/`,
        expect.objectContaining({
          data: expect.objectContaining({query: 'Follow up on that'}),
        })
      );
    });
    // The open conversation was kept, not swapped for a fresh one.
    expect(postChat).not.toHaveBeenCalled();
  });

  it('starts a fresh conversation with newChat', async () => {
    sessionStorage.setItem('seer-explorer-run-id', '7');
    MockApiClient.addMockResponse({
      url: `${chatUrl}7/`,
      method: 'GET',
      body: {
        billing_feature: 1,
        session: {run_id: 7, blocks: [], status: 'completed', updated_at: ''},
      },
    });
    const postExisting = MockApiClient.addMockResponse({
      url: `${chatUrl}7/`,
      method: 'POST',
      body: {run_id: 7},
    });

    render(tree('Start over', true), {organization});
    await userEvent.click(await screen.findByRole('button', {name: 'ask-seer'}));

    // Posting to the collection URL (no run id) is what starts a new run.
    await waitFor(() => {
      expect(postChat).toHaveBeenCalledWith(
        chatUrl,
        expect.objectContaining({
          data: expect.objectContaining({query: 'Start over', referrer: 'autofix'}),
        })
      );
    });
    expect(postExisting).not.toHaveBeenCalled();
  });

  describe('while the chat is popped out', () => {
    beforeEach(() => {
      Object.defineProperty(window, 'documentPictureInPicture', {
        configurable: true,
        writable: true,
        value: {
          window: null,
          requestWindow: jest
            .fn()
            .mockResolvedValue({
              document: document.implementation.createHTMLDocument('pip'),
              close: jest.fn(),
              focus: jest.fn(),
              addEventListener: jest.fn(),
              removeEventListener: jest.fn(),
              closed: false,
            }),
        },
      });
    });

    afterEach(() => {
      delete (window as {documentPictureInPicture?: unknown}).documentPictureInPicture;
    });

    it('disables entry points rather than dropping their message', async () => {
      render(tree('Run the next Autofix step'), {organization});

      const askSeer = await screen.findByRole('button', {name: 'ask-seer'});
      expect(askSeer).toBeEnabled();

      // Opening the Explorer can only focus a popped-out window, so a message
      // sent from outside it would never arrive.
      await userEvent.click(screen.getByRole('button', {name: 'pop-out'}));

      await waitFor(() => expect(askSeer).toBeDisabled());
      expect(postChat).not.toHaveBeenCalled();
    });
  });

  it('leaves the message in the composer when the organization is out of credits', async () => {
    const creditsOrganization = OrganizationFixture({
      ...organization,
      features: [...organization.features, 'token-billed-seer-enabled'],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-models/`,
      body: SeerModelsFixture(),
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/chat-model-selection/`,
      body: {last_model_selection: null, default_model_selection: null},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/seer/credit-check/`,
      match: [MockApiClient.matchQuery({operation: 'agent_chat_message'})],
      body: {hasEnoughCredits: false},
    });

    render(tree('Why is this issue spiking?'), {organization: creditsOrganization});
    await userEvent.click(await screen.findByRole('button', {name: 'ask-seer'}));

    expect(await screen.findByTestId('seer-explorer-out-of-credits')).toBeInTheDocument();
    expect(
      await screen.findByRole('combobox', {name: 'Ask Seer a question'})
    ).toHaveTextContent('Why is this issue spiking?');
    expect(postChat).not.toHaveBeenCalled();
  });

  it('leaves the entry point disabled with no provider above it', () => {
    render(<AskSeerButton query="anything" />, {organization});

    expect(screen.getByRole('button', {name: 'ask-seer'})).toBeDisabled();
  });
});
