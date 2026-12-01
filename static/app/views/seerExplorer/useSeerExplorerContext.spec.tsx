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

/** An "Ask Seer" entry point that attaches what it's about to the next message. */
function AttachEntryPoint({
  chip,
  label,
}: {
  chip: ContextChip | ContextChip[];
  label: string;
}) {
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

/** The autofix page's nodes, which an autofix step's chip goes under. */
const IssueNode = registerLLMContext(
  'issue-detail',
  ({children}: {children: ReactNode}) => <Fragment>{children}</Fragment>
);
const AutofixNode = registerLLMContext('autofix', ({children}: {children: ReactNode}) => (
  <Fragment>{children}</Fragment>
));
const AutofixStepNode = registerLLMContext(
  'autofix-step',
  ({children}: {children: ReactNode}) => <Fragment>{children}</Fragment>
);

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
                {entryPoints}
              </SeerExplorerSidebarLayout>
            </SeerExplorerContextProvider>
          </GlobalDrawer>
        </PictureInPictureProvider>
      </SeerExplorerChatStateProvider>
    </SeerExplorerSessionsProvider>
  );
}

describe('SeerExplorerContextProvider shortcuts', () => {
  const organization = OrganizationFixture({
    openMembership: true,
    hideAiFeatures: false,
    features: ['seer-explorer'],
  });
  const chatUrl = `/organizations/${organization.slug}/seer/explorer-chat/`;

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    sessionStorage.clear();
    localStorage.clear();

    MockApiClient.addMockResponse({url: chatUrl, method: 'GET', body: {session: null}});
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
  const hypotheses: ContextChip[] = ['a', 'b', 'c', 'd'].map(id => ({
    type: 'hypothesis',
    id: `hypothesis-${id}`,
    title: `Hypothesis ${id}`,
    data: {hypothesis: {id}},
  }));
  const entryPointChips: Array<[string, ContextChip | ContextChip[], string]> = [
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
    ['hypotheses panel', hypotheses, '4 hypotheses'],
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
    [
      'autofix rethink button',
      {
        type: 'autofix-step',
        id: 'root_cause',
        step: 'root_cause',
        title: 'Root Cause',
        data: {autofixStep: 'root_cause'},
      },
      '1 autofix step',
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

    it("sends each item's node in the page context with the next message, then clears it", async () => {
      renderPage(<AttachEntryPoint chip={chip} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
      await userEvent.type(await getSeerExplorerInput(), 'why did it jump?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => expect(postChat).toHaveBeenCalled());
      const {query, on_page_context, ...rest} = postChat.mock.calls[0][1].data;
      expect(query).toBe('why did it jump?');
      // Chip context only travels as page context nodes.
      expect(rest).not.toHaveProperty('chat_prompt');
      expect(rest).not.toHaveProperty('chat_prompt_context');
      expect(getAttachedNodes(on_page_context)).toEqual(
        [chip]
          .flat()
          .map(item =>
            expect.objectContaining({
              data: expect.objectContaining({
                itemType: item.type,
                title: item.title,
                data: item.data,
              }),
            })
          )
      );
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

    it('removes the chip and its nodes', async () => {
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

  it("sends an autofix step's chip under that step's node on the autofix page", async () => {
    mockRoute('/issues/:groupId/autofix/');
    const [, autofixStep, label] = entryPointChips.find(
      ([name]) => name === 'autofix rethink button'
    )!;
    render(
      tree(
        <IssueNode>
          <AutofixNode>
            <AutofixStepNode>
              <AttachEntryPoint chip={autofixStep} label="attach" />
            </AutofixStepNode>
          </AutofixNode>
        </IssueNode>
      ),
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
    expect(await screen.findByRole('group', {name: label})).toBeInTheDocument();
    await userEvent.type(await getSeerExplorerInput(), 'is this right?');
    await userEvent.keyboard('{Enter}');

    await waitFor(() => expect(postChat).toHaveBeenCalled());
    const {nodes} = JSON.parse(postChat.mock.calls[0][1].data.on_page_context);
    expect(nodes).toEqual(
      expect.arrayContaining([
        expect.objectContaining({
          nodeType: 'issue-detail',
          children: [
            expect.objectContaining({
              nodeType: 'autofix',
              children: [
                expect.objectContaining({
                  nodeType: 'autofix-step',
                  children: [
                    expect.objectContaining({
                      nodeType: 'attached-context',
                      data: expect.objectContaining({
                        itemType: 'autofix-step',
                        title: 'Root Cause',
                        data: {autofixStep: 'root_cause'},
                      }),
                    }),
                  ],
                }),
              ],
            }),
          ],
        }),
      ])
    );
  });

  it("doesn't offer a chip where the page context is an ASCII rendering", async () => {
    mockRoute('/explore/discover/homepage/');
    renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

    await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
    await getSeerExplorerInput();
    expect(screen.queryByRole('button', {name: 'attach'})).not.toBeInTheDocument();
  });

  const widget: ContextChip = {
    type: 'widget',
    id: '7',
    title: 'p95 latency',
    data: {title: 'p95 latency'},
  };
  const otherWidget: ContextChip = {
    type: 'widget',
    id: '8',
    title: 'Error rate',
    data: {title: 'Error rate'},
  };
  const block: ContextChip = {
    type: 'investigation-block',
    id: 'block-2',
    title: 'Latency query',
    data: {block: {id: 'block-2'}},
  };

  function getAttachedItemData(onPageContext: string) {
    return getAttachedNodes(onPageContext).map(
      (node: LLMContextNodeSnapshot) => (node.data as {data: unknown}).data
    );
  }

  it('counts items of the same type on one chip, and the same item once', async () => {
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={widget} label="attach-widget" />
        <AttachEntryPoint chip={otherWidget} label="attach-other-widget" />
        <AttachEntryPoint chip={block} label="attach-block" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-widget'}));
    await userEvent.click(screen.getByRole('button', {name: 'attach-widget'}));
    expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'attach-other-widget'}));
    await userEvent.click(screen.getByRole('button', {name: 'attach-block'}));

    expect(await screen.findByRole('group', {name: '2 widgets'})).toBeInTheDocument();
    expect(screen.queryByRole('group', {name: '1 widget'})).not.toBeInTheDocument();
    expect(screen.getByRole('group', {name: '1 block'})).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Remove 2 widgets from context'})
    ).toBeInTheDocument();

    // Seer still gets one node per item.
    await userEvent.type(await getSeerExplorerInput(), 'compare them');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postChat).toHaveBeenCalled());
    expect(getAttachedItemData(postChat.mock.calls[0][1].data.on_page_context)).toEqual([
      widget.data,
      otherWidget.data,
      block.data,
    ]);
  });

  it('adds all hypotheses to the hypothesis chip, counting each once', async () => {
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={hypotheses[0]!} label="attach-hypothesis" />
        <AttachEntryPoint chip={hypotheses} label="attach-hypotheses" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-hypothesis'}));
    expect(await screen.findByRole('group', {name: '1 hypothesis'})).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'attach-hypotheses'}));

    expect(await screen.findByRole('group', {name: '4 hypotheses'})).toBeInTheDocument();
    expect(screen.getAllByRole('group', {name: /hypothes/})).toHaveLength(1);

    await userEvent.type(await getSeerExplorerInput(), 'which one?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postChat).toHaveBeenCalled());
    expect(getAttachedItemData(postChat.mock.calls[0][1].data.on_page_context)).toEqual(
      hypotheses.map(hypothesis => hypothesis.data)
    );
  });

  it('removes every item of the chip and their nodes, leaving other chips', async () => {
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={[widget, otherWidget]} label="attach-widgets" />
        <AttachEntryPoint chip={block} label="attach-block" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-widgets'}));
    await userEvent.click(screen.getByRole('button', {name: 'attach-block'}));
    await userEvent.click(
      await screen.findByRole('button', {name: 'Remove 2 widgets from context'})
    );

    expect(screen.queryByRole('group', {name: '2 widgets'})).not.toBeInTheDocument();
    expect(screen.getByRole('group', {name: '1 block'})).toBeInTheDocument();

    await userEvent.type(await getSeerExplorerInput(), 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postChat).toHaveBeenCalled());
    expect(getAttachedItemData(postChat.mock.calls[0][1].data.on_page_context)).toEqual([
      block.data,
    ]);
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
    const postFailing = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      statusCode: 500,
      body: {detail: 'Failed to start or continue chat session'},
    });
    renderPage(<AttachEntryPoint chip={[widget, otherWidget]} label="attach" />);

    await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
    await userEvent.type(await getSeerExplorerInput(), 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(1));

    expect(await screen.findByRole('group', {name: '2 widgets'})).toBeInTheDocument();

    // The retry carries both items' nodes again.
    await userEvent.click(await getSeerExplorerInput());
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postFailing).toHaveBeenCalledTimes(2));
    expect(
      getAttachedItemData(postFailing.mock.calls[1][1].data.on_page_context)
    ).toEqual([widget.data, otherWidget.data]);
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
      renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
      expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();
      expect(screen.queryByText('Earlier answer')).not.toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => expect(postChat).toHaveBeenCalled());
      expect(postExisting).not.toHaveBeenCalled();
    });

    it('joins the conversation on screen when Explorer is open', async () => {
      renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

      await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
      expect(await screen.findByText('Earlier answer')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'attach'}));
      expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();
      expect(screen.getByText('Earlier answer')).toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');

      await waitFor(() => expect(postExisting).toHaveBeenCalled());
      expect(
        getAttachedNodes(postExisting.mock.calls[0][1].data.on_page_context)
      ).toEqual([
        expect.objectContaining({data: expect.objectContaining({itemType: 'widget'})}),
      ]);
    });
  });

  describe("when the conversation on screen can't take a message", () => {
    beforeEach(() => {
      ConfigStore.set('user', UserFixture({id: '1'}));
      sessionStorage.setItem('seer-explorer-run-id', '8');
    });

    async function attachAndSend() {
      await userEvent.click(await screen.findByRole('button', {name: 'open-explorer'}));
      await userEvent.click(await screen.findByRole('button', {name: 'attach'}));
      expect(await screen.findByRole('group', {name: '1 widget'})).toBeInTheDocument();

      await userEvent.type(await getSeerExplorerInput(), 'why?');
      await userEvent.keyboard('{Enter}');
      // A new chat, carrying the chip.
      await waitFor(() => expect(postChat).toHaveBeenCalled());
      expect(getAttachedNodes(postChat.mock.calls[0][1].data.on_page_context)).toEqual([
        expect.objectContaining({data: expect.objectContaining({itemType: 'widget'})}),
      ]);
    }

    it("moves the chip to a new chat from someone else's run", async () => {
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
      renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

      await attachAndSend();
    });

    it('moves the chip to a new chat from a run that failed to load', async () => {
      MockApiClient.addMockResponse({
        url: `${chatUrl}8/`,
        method: 'GET',
        statusCode: 500,
        body: {detail: 'Failed to fetch run state'},
      });
      renderPage(<AttachEntryPoint chip={entryPointChips[0]![1]} label="attach" />);

      await attachAndSend();
    });
  });

  it('focuses the composer for each attach, with Explorer already open', async () => {
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={entryPointChips[0]![1]} label="attach-widget" />
        <AttachEntryPoint chip={entryPointChips[4]![1]} label="attach-block" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-widget'}));
    const editor = await getSeerExplorerInput();
    await waitFor(() => expect(editor).toHaveFocus());

    await userEvent.click(screen.getByRole('button', {name: 'attach-block'}));
    await waitFor(() => expect(editor).toHaveFocus());
  });

  it('keeps a chip attached while the first message is creating the run', async () => {
    let finishSend!: () => void;
    const postDelayed = MockApiClient.addMockResponse({
      url: chatUrl,
      method: 'POST',
      body: {run_id: 1},
      asyncDelay: new Promise<void>(resolve => {
        finishSend = resolve;
      }),
    });
    renderPage(
      <Fragment>
        <AttachEntryPoint chip={entryPointChips[0]![1]} label="attach-widget" />
        <AttachEntryPoint chip={entryPointChips[4]![1]} label="attach-block" />
      </Fragment>
    );

    await userEvent.click(await screen.findByRole('button', {name: 'attach-widget'}));
    await userEvent.type(await getSeerExplorerInput(), 'why?');
    await userEvent.keyboard('{Enter}');
    await waitFor(() => expect(postDelayed).toHaveBeenCalled());

    // Explorer is showing the unsaved chat, so the next chip joins it.
    await userEvent.click(screen.getByRole('button', {name: 'attach-block'}));
    expect(await screen.findByRole('group', {name: '1 block'})).toBeInTheDocument();

    act(() => finishSend());
    await waitFor(() => expect(sessionStorage.getItem('seer-explorer-run-id')).toBe('1'));
    expect(screen.getByRole('group', {name: '1 block'})).toBeInTheDocument();
  });
});
