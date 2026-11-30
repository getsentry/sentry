import {Fragment, type ReactNode} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {act, render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {GlobalDrawer} from '@sentry/scraps/drawer';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import {ConfigStore} from 'sentry/stores/configStore';

import {SeerExplorerSidebarLayout} from './components/sidebar/seerExplorerSidebarLayout';
import type {LLMContextNodeSnapshot} from './contexts/llmContextTypes';
import {registerLLMContext} from './contexts/registerLLMContext';
import {useAddContextChip} from './hooks/useContextChips';
import type {ContextChip} from './contextChips';
import {SeerExplorerChatStateProvider} from './seerExplorerChatStateContext';
import {SeerExplorerContextProvider} from './seerExplorerContextProvider';
import {SeerExplorerSessionsProvider} from './seerExplorerSessionContext';
import {useSeerExplorerContext} from './useSeerExplorerContext';
import * as seerExplorerUtils from './utils';

async function getSeerExplorerInput() {
  const editor = await screen.findByRole('combobox', {name: 'Ask Seer a question'});
  // user-event does not yet recognize contenteditable="plaintext-only".
  editor.setAttribute('contenteditable', 'true');
  return editor;
}

/** An "Ask Seer" entry point somewhere in the app. */
function AskSeerEntryPoint({label, prompt}: {label: string; prompt: string}) {
  const {openChatPrompt} = useSeerExplorerContext();
  return (
    <button
      type="button"
      onClick={() => openChatPrompt({prompt, context: {widget: 'p95 latency'}})}
    >
      {label}
    </button>
  );
}

/** An "Ask Seer" entry point that attaches what it's about to the next message. */
function AttachEntryPoint({chip, label}: {chip: ContextChip; label: string}) {
  const addContextChip = useAddContextChip();
  if (!addContextChip) {
    return null;
  }
  return (
    <button type="button" onClick={() => addContextChip(chip)}>
      {label}
    </button>
  );
}

/** The page the entry points sit in, whose node their chips' nodes go under. */
const PageNode = registerLLMContext('issue-list', ({children}: {children: ReactNode}) => (
  <Fragment>{children}</Fragment>
));

/** Stands in for the top-bar toggle. */
function OpenExplorer() {
  const {openSeerExplorer} = useSeerExplorerContext();
  return (
    <button type="button" onClick={() => openSeerExplorer()}>
      open-explorer
    </button>
  );
}

function tree(entryPoints?: ReactNode) {
  return (
    <SeerExplorerSessionsProvider>
      <SeerExplorerChatStateProvider>
        <PictureInPictureProvider>
          <GlobalDrawer>
            <SeerExplorerContextProvider>
              <SeerExplorerSidebarLayout>
                <OpenExplorer />
                <AskSeerEntryPoint label="ask-widget" prompt="What about this widget?" />
                <AskSeerEntryPoint
                  label="ask-dashboard"
                  prompt="What about this dashboard?"
                />
                {entryPoints}
              </SeerExplorerSidebarLayout>
            </SeerExplorerContextProvider>
          </GlobalDrawer>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
}

describe('openChatPrompt', () => {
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

    MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
    postChat = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1},
    });
    MockApiClient.addMockResponse({
      url: `${chatUrl}1/`,
      method: 'GET',
      body: {session: {run_id: 1, blocks: [], status: 'completed', updated_at: ''}},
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

  it.each([
    ['+', 'AZERTY zoom in'],
    ['=', 'AZERTY zoom in'],
    ['-', 'QWERTZ zoom out'],
  ])('preserves browser zoom for Cmd+%s (%s)', key => {
    const platform = jest
      .spyOn(window.navigator, 'platform', 'get')
      .mockReturnValue('MacIntel');

    try {
      render(tree(), {organization});
      const event = new KeyboardEvent('keydown', {
        key,
        code: 'Slash',
        metaKey: true,
        bubbles: true,
        cancelable: true,
      });

      act(() => {
        document.dispatchEvent(event);
      });

      expect(
        screen.queryByRole('combobox', {name: 'Ask Seer a question'})
      ).not.toBeInTheDocument();
      expect(event.defaultPrevented).toBe(false);
    } finally {
      platform.mockRestore();
    }
  });

  it('opens Seer when Cmd+Shift+7 reports the digit on QWERTZ', async () => {
    const platform = jest
      .spyOn(window.navigator, 'platform', 'get')
      .mockReturnValue('MacIntel');

    try {
      render(tree(), {organization});
      const event = new KeyboardEvent('keydown', {
        key: '7',
        code: 'Digit7',
        metaKey: true,
        shiftKey: true,
        bubbles: true,
        cancelable: true,
      });

      act(() => {
        document.dispatchEvent(event);
      });

      expect(
        await screen.findByRole('combobox', {name: 'Ask Seer a question'})
      ).toBeInTheDocument();
      expect(event.defaultPrevented).toBe(true);
    } finally {
      platform.mockRestore();
    }
  });

  it("shows the question as Seer's and sends it with the reply", async () => {
    render(tree(), {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));

    expect(await screen.findByText('What about this widget?')).toBeInTheDocument();
    expect(postChat).not.toHaveBeenCalled();

    await userEvent.type(await getSeerExplorerInput(), 'why did it jump?');
    await userEvent.keyboard('{Enter}');

    await waitFor(() => {
      expect(postChat).toHaveBeenCalledWith(
        chatUrl,
        expect.objectContaining({
          data: expect.objectContaining({
            query: 'why did it jump?',
            chat_prompt: 'What about this widget?',
            chat_prompt_context: JSON.stringify({widget: 'p95 latency'}),
          }),
        })
      );
    });
  });

  describe('with an earlier run in this tab', () => {
    let postExisting!: jest.Mock;

    beforeEach(() => {
      // The chat state restores its run id from session storage on mount.
      sessionStorage.setItem('seer-explorer-run-id', '7');
      MockApiClient.addMockResponse({
        url: `${chatUrl}7/`,
        method: 'GET',
        body: {
          session: {
            run_id: 7,
            blocks: [
              {
                id: 'user-1',
                message: {role: 'user', content: 'Earlier question'},
                timestamp: '2024-01-01T00:00:00Z',
              },
              {
                id: 'assistant-1',
                message: {role: 'assistant', content: 'Earlier answer'},
                timestamp: '2024-01-01T00:01:00Z',
              },
            ],
            status: 'completed',
            updated_at: '2024-01-01T00:01:00Z',
          },
        },
      });
      postExisting = MockApiClient.addMockResponse({
        url: `${chatUrl}7/`,
        method: 'POST',
        body: {run_id: 7},
      });
    });

    it('starts a new chat when Explorer is closed', async () => {
      render(tree(), {organization});

      await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
      expect(await screen.findByText('What about this widget?')).toBeInTheDocument();
      expect(screen.queryByText('Earlier answer')).not.toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => {
        expect(postChat).toHaveBeenCalledWith(
          chatUrl,
          expect.objectContaining({
            data: expect.objectContaining({chat_prompt: 'What about this widget?'}),
          })
        );
      });
      expect(postExisting).not.toHaveBeenCalled();
    });

    it('joins the conversation on screen when Explorer is open', async () => {
      render(tree(), {organization});

      await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
      expect(await screen.findByText('Earlier answer')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'ask-widget'}));
      expect(await screen.findByText('What about this widget?')).toBeInTheDocument();
      expect(screen.getByText('Earlier answer')).toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => {
        expect(postExisting).toHaveBeenCalledWith(
          `${chatUrl}7/`,
          expect.objectContaining({
            data: expect.objectContaining({chat_prompt: 'What about this widget?'}),
          })
        );
      });
    });
  });

  describe("when the conversation on screen can't take a reply", () => {
    beforeEach(() => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      sessionStorage.setItem('seer-explorer-run-id', '8');
    });

    async function askAndReply() {
      await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
      await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
      expect(await screen.findByText('What about this widget?')).toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');
      await waitFor(() => {
        expect(postChat).toHaveBeenCalledWith(
          chatUrl,
          expect.objectContaining({
            data: expect.objectContaining({chat_prompt: 'What about this widget?'}),
          })
        );
      });
    }

    it("moves the question to a new chat from someone else's run", async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}8/`,
        method: 'GET',
        body: {
          session: {
            run_id: 8,
            owner_user_id: 2,
            blocks: [
              {
                id: 'assistant-1',
                message: {role: 'assistant', content: 'Their answer'},
                timestamp: '2024-01-01T00:01:00Z',
              },
            ],
            status: 'completed',
            updated_at: '2024-01-01T00:01:00Z',
          },
        },
      });
      render(tree(), {organization});

      await askAndReply();
    });

    it('moves the question to a new chat from a run that failed to load', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}8/`,
        method: 'GET',
        statusCode: 500,
        body: {detail: 'Failed to fetch run state'},
      });
      render(tree(), {organization});

      await askAndReply();
    });
  });

  it('puts the cursor in the composer for each new question', async () => {
    render(tree(), {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
    const editor = await getSeerExplorerInput();
    await waitFor(() => expect(editor).toHaveFocus());

    // Explorer is already open now; clicking elsewhere must still hand focus back.
    await userEvent.click(screen.getByRole('button', {name: 'ask-dashboard'}));
    await waitFor(() => expect(editor).toHaveFocus());
  });

  it('keeps a question asked while the first reply is creating the run', async () => {
    let finishSend!: () => void;
    const postDelayed = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1},
      asyncDelay: new Promise<void>(resolve => {
        finishSend = resolve;
      }),
    });
    render(tree(), {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
    await userEvent.type(await getSeerExplorerInput(), 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postDelayed).toHaveBeenCalled());

    // Explorer is showing the unsaved chat, so a second question joins it.
    await userEvent.click(screen.getByRole('button', {name: 'ask-dashboard'}));
    expect(await screen.findByText('What about this dashboard?')).toBeInTheDocument();

    act(() => finishSend());
    await waitFor(() => expect(sessionStorage.getItem('seer-explorer-run-id')).toBe('1'));
    expect(screen.getByText('What about this dashboard?')).toBeInTheDocument();
  });

  it('puts the question back after every failed reply, so each attempt carries it', async () => {
    const postFailing = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      statusCode: 500,
      body: {detail: 'Failed to start or continue chat session'},
    });
    render(tree(), {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
    const editor = await getSeerExplorerInput();
    await userEvent.type(editor, 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(1));

    // The failed reply is back in the composer and the question is back above it.
    await waitFor(() => expect(editor).toHaveTextContent(/^why\?$/));
    expect(screen.getByText('What about this widget?')).toBeInTheDocument();

    // Every failure puts it back, not only the first.
    for (const attempt of [2, 3]) {
      await waitFor(() => expect(editor).toHaveTextContent(/^why\?$/));
      await userEvent.click(editor);
      await userEvent.keyboard('{Enter}');
      await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(attempt));
      expect(postFailing).toHaveBeenLastCalledWith(
        chatUrl,
        expect.objectContaining({
          data: expect.objectContaining({chat_prompt: 'What about this widget?'}),
        })
      );
    }
  });

  it('keeps one question, replacing it on each click', async () => {
    render(tree(), {organization});

    await userEvent.click(await screen.findByRole('button', {name: 'ask-widget'}));
    await userEvent.click(screen.getByRole('button', {name: 'ask-widget'}));
    expect(await screen.findAllByText('What about this widget?')).toHaveLength(1);

    await userEvent.click(screen.getByRole('button', {name: 'ask-dashboard'}));
    expect(await screen.findByText('What about this dashboard?')).toBeInTheDocument();
    expect(screen.queryByText('What about this widget?')).not.toBeInTheDocument();
  });
});

describe('addContextChip', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: ['seer-explorer'],
  });
  const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

  let postChat!: jest.Mock;

  /** Puts the test on `route`, as the composer and the page context capture see it. */
  function mockRoute(route: string) {
    jest.spyOn(seerExplorerUtils, 'usePageRouteString').mockReturnValue(route);
    jest
      .spyOn(seerExplorerUtils, 'usePageReferrer')
      .mockReturnValue({getPageReferrer: () => route});
  }

  beforeEach(() => {
    // The issue list sends the structured snapshot as its page context.
    mockRoute('/issues/');
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    localStorage.clear();

    MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
    postChat = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1},
    });
    MockApiClient.addMockResponse({
      url: `${chatUrl}1/`,
      method: 'GET',
      body: {session: {run_id: 1, blocks: [], status: 'completed', updated_at: ''}},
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

  afterEach(() => {
    jest.restoreAllMocks();
  });

  function renderPage(entryPoints: ReactNode) {
    return render(tree(<PageNode>{entryPoints}</PageNode>), {organization});
  }

  /** The attached-context nodes under the page's node in a message's page context. */
  function getAttachedNodes(onPageContext: string) {
    const page = JSON.parse(onPageContext).nodes.find(
      (node: LLMContextNodeSnapshot) => node.nodeType === 'issue-list'
    );
    return page.children.filter(
      (node: LLMContextNodeSnapshot) => node.nodeType === 'attached-context'
    );
  }

  // One per "Ask Seer" entry point, shaped as that entry point builds it.
  const entryPointChips: Array<[string, ContextChip, string]> = [
    [
      'dashboard widget',
      {type: 'widget', id: '7', title: 'p95 latency', data: {title: 'p95 latency'}},
      '1 widget',
    ],
    [
      'investigation header',
      {
        type: 'investigation',
        id: 'investigation-1',
        title: 'Database latency',
        data: {nodeType: 'investigation', data: {id: 'investigation-1'}},
      },
      '1 investigation',
    ],
    [
      'hypothesis',
      {
        type: 'hypothesis',
        id: 'hypothesis-1',
        title: 'The cache is cold',
        data: {hypothesis: {id: 'hypothesis-1'}},
      },
      '1 hypothesis',
    ],
    [
      'hypotheses panel',
      {
        type: 'hypothesis',
        id: 'investigation-1:all',
        count: 4,
        data: {hypotheses: [{id: 'a'}, {id: 'b'}, {id: 'c'}, {id: 'd'}]},
      },
      '4 hypotheses',
    ],
    [
      'investigation block',
      {
        type: 'investigation-block',
        id: 'block-2',
        title: 'Latency query',
        data: {block: {id: 'block-2'}},
      },
      '1 block',
    ],
  ];

  describe.each(entryPointChips)('from the %s', (_name, chip, label) => {
    it('attaches a chip and focuses the composer without sending', async () => {
      renderPage(<AttachEntryPoint chip={chip} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));

      expect(await screen.findByRole('group', {name: label})).toBeInTheDocument();
      const editor = await getSeerExplorerInput();
      await waitFor(() => expect(editor).toHaveFocus());
      expect(postChat).not.toHaveBeenCalled();
    });

    it("sends the chip's node in the page context with the next message, then clears it", async () => {
      renderPage(<AttachEntryPoint chip={chip} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
      await userEvent.type(await getSeerExplorerInput(), 'why did it jump?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => expect(postChat).toHaveBeenCalled());
      const {query, on_page_context, chat_prompt} = postChat.mock.calls[0][1].data;
      expect(query).toBe('why did it jump?');
      // A chip is the user's own context, not a question from Seer.
      expect(chat_prompt).toBeUndefined();
      expect(getAttachedNodes(on_page_context)).toEqual([
        expect.objectContaining({
          // As JSON, which leaves out a chip's unset title or count.
          data: expect.objectContaining(
            JSON.parse(
              JSON.stringify({
                itemType: chip.type,
                title: chip.title,
                count: chip.count,
                data: chip.data,
              })
            )
          ),
        }),
      ]);
      await waitFor(() =>
        expect(screen.queryByRole('group', {name: label})).not.toBeInTheDocument()
      );

      // Spent: the next message, to the run the first one started, carries no chip.
      const postRun = MockApiClient.addMockResponse({
        url: `${chatUrl}1/`,
        method: 'POST',
        body: {run_id: 1},
      });
      await userEvent.type(await getSeerExplorerInput(), 'and now?');
      await userEvent.keyboard('{Enter}');
      await waitFor(() => expect(postRun).toHaveBeenCalled());
      expect(getAttachedNodes(postRun.mock.calls[0][1].data.on_page_context)).toEqual([]);
    });

    it('removes the chip and its node', async () => {
      renderPage(<AttachEntryPoint chip={chip} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
      await userEvent.click(
        await screen.findByRole('button', {name: `Remove ${label} from context`})
      );

      expect(screen.queryByRole('group', {name: label})).not.toBeInTheDocument();
      const editor = await getSeerExplorerInput();
      expect(editor).toHaveFocus();

      await userEvent.type(editor, 'why?');
      await userEvent.keyboard('{Enter}');
      await waitFor(() => expect(postChat).toHaveBeenCalled());
      expect(getAttachedNodes(postChat.mock.calls[0][1].data.on_page_context)).toEqual(
        []
      );
    });
  });

  it("doesn't offer a chip where the page context is an ASCII rendering", async () => {
    mockRoute('/explore/discover/homepage/');
    renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

    await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
    await getSeerExplorerInput();
    expect(screen.queryByRole('button', {name: 'attach'})).not.toBeInTheDocument();
  });

  it('shows the same item once, and different items side by side', async () => {
    const [, widget] = entryPointChips[0]!;
    const [, block] = entryPointChips[4]!;
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={widget} label="attach-widget" />
        <AttachEntryPoint chip={block} label="attach-block" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-widget'}));
    await userEvent.click(screen.getByRole('button', {name: 'attach-widget'}));
    await userEvent.click(screen.getByRole('button', {name: 'attach-block'}));

    expect(await screen.findAllByRole('group', {name: '1 widget'})).toHaveLength(1);
    expect(screen.getByRole('group', {name: '1 block'})).toBeInTheDocument();

    await userEvent.type(await getSeerExplorerInput(), 'compare them');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postChat).toHaveBeenCalled());
    expect(
      getAttachedNodes(postChat.mock.calls[0][1].data.on_page_context).map(
        (node: LLMContextNodeSnapshot) => (node.data as {itemType: string}).itemType
      )
    ).toEqual(['widget', 'investigation-block']);
  });

  it('drops the chip when the page it was attached from goes away', async () => {
    const [, chip] = entryPointChips[0]!;
    const {rerender} = renderPage(<AttachEntryPoint chip={chip} label="attach" />);

    await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
    expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();

    rerender(tree());

    await waitFor(() =>
      expect(screen.queryByRole('group', {name: '1 widget'})).not.toBeInTheDocument()
    );
  });

  it('puts the chips back when the message fails to send', async () => {
    const [, chip] = entryPointChips[0]!;
    const postFailing = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      statusCode: 500,
      body: {detail: 'Failed to start or continue chat session'},
    });
    renderPage(<AttachEntryPoint chip={chip} label="attach" />);

    await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
    await userEvent.type(await getSeerExplorerInput(), 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(1));

    expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();

    // The retry carries the chip's node again.
    await userEvent.click(await getSeerExplorerInput());
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(2));
    expect(getAttachedNodes(postFailing.mock.calls[1][1].data.on_page_context)).toEqual([
      expect.objectContaining({data: expect.objectContaining({itemType: 'widget'})}),
    ]);
  });
});
