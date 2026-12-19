import {Fragment, useState} from 'react';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

import {Container} from '@sentry/scraps/layout';
import {PictureInPictureProvider} from '@sentry/scraps/pictureInPicture';

import * as Storybook from 'sentry/stories';
import {safeParseQueryKey} from 'sentry/utils/api/apiQueryKey';
import {OrganizationContext} from 'sentry/utils/organizationContext';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SeerExplorerContent} from 'sentry/views/seerExplorer/components/seerExplorerContent';
import {
  SeerExplorerChatDispatchContext,
  SeerExplorerChatStateContext,
} from 'sentry/views/seerExplorer/seerExplorerChatStateContext';
import {SeerExplorerSessionsProvider} from 'sentry/views/seerExplorer/seerExplorerSessionContext';
import type {
  Block,
  PendingUserInput,
  SeerExplorerResponse,
} from 'sentry/views/seerExplorer/types';

const RUN_ID = 4242;

// Fixture times count from shortly before the story loads: a run awaiting input shows a live
// elapsed timer, which fixed dates would put hours in the past.
const CONVERSATION_START = Date.now() - 70_000;
const at = (secondsIn: number) =>
  new Date(CONVERSATION_START + secondsIn * 1000).toISOString();
const APPROVAL_ID = '11111111-1111-4111-8111-111111111111';

type Session = NonNullable<SeerExplorerResponse['session']>;

/**
 * The organization's Seer credits, which getsentry reads for the out-of-credits CTA and the
 * auto-reload modal it opens.
 */
interface Wallet {
  autoReloadEnabled: boolean;
  remaining: number;
  total: number;
}

/**
 * Answers every query the chat window makes from fixtures, so the story never reaches the API.
 * Without a wallet, the wallet's requests fail as they do for an org without token-billed Seer.
 * Per-query options outrank client defaults, which is why this replaces `queryFn` after
 * defaulting rather than setting a default. Sending a message is a mutation and is not stubbed.
 */
class FixtureQueryClient extends QueryClient {
  session: Session | null;
  hasEnoughCredits: boolean;
  wallet: Wallet | undefined;

  constructor(session: Session | null, hasEnoughCredits: boolean, wallet?: Wallet) {
    super({defaultOptions: {queries: {retry: false}}});
    this.session = session;
    this.hasEnoughCredits = hasEnoughCredits;
    this.wallet = wallet;
  }

  respond(url: string): unknown {
    if (url.includes(`/seer/explorer-chat/${RUN_ID}/`)) {
      return {session: this.session} satisfies SeerExplorerResponse;
    }
    if (url.includes('/seer/credit-check/')) {
      return {hasEnoughCredits: this.hasEnoughCredits};
    }
    if (this.wallet && url.includes('/seer-wallet/auto-top-up/')) {
      return {
        enabled: this.wallet.autoReloadEnabled,
        thresholdCredits: 100,
        topUpCredits: 500,
        dailySpendCapCents: 5000,
      };
    }
    if (url.includes('/seer-wallet/')) {
      if (!this.wallet) {
        throw new Error('This story has no wallet');
      }
      const {remaining, total} = this.wallet;
      return {
        balance: remaining,
        dailyLimit: null,
        percentUsed: 1 - remaining / total,
        included: {remaining, resetsAt: null, total},
        purchased: {remaining: 0, expiresAt: null, total: 0},
      };
    }
    // Run history, integrations and the like: every other query in the window is a list.
    return [];
  }

  override defaultQueryOptions: QueryClient['defaultQueryOptions'] = options => {
    const defaulted = super.defaultQueryOptions(options);
    const url = safeParseQueryKey(defaulted.queryKey)?.url ?? '';
    // `then` turns a fixture that throws into a failed query.
    const queryFn = () =>
      Promise.resolve().then(() => ({json: this.respond(url), headers: {}}));
    // Each fixture matches the response type of the query that asked for it.
    return {...defaulted, queryFn: queryFn as never};
  };
}

const noopDispatch = () => {};

interface ChatWindowProps {
  /** A new chat when null. */
  session: Session | null;
  /**
   * Turns on `token-billed-seer-enabled`, and answers the chat's credit check
   * with this.
   */
  hasEnoughCredits?: boolean;
  initialQuery?: string;
  /** Text a link filled in the composer of a new chat. */
  linkPrompt?: string;
  /** Viewed by a billing member of an organization with these credits. */
  wallet?: Wallet;
}

/**
 * The whole Explorer chat window — header, transcript, pending-input blocks, and composer — as
 * the sidebar renders it, for a fixed run.
 */
function ChatWindow({
  session,
  hasEnoughCredits,
  initialQuery,
  linkPrompt,
  wallet,
}: ChatWindowProps) {
  const organization = useOrganization();
  const [queryClient] = useState(
    () => new FixtureQueryClient(session, hasEnoughCredits ?? true, wallet)
  );

  return (
    <OrganizationContext.Provider
      value={{
        ...organization,
        // A story with a wallet is viewed by a billing member, and one without by a member
        // without billing, whatever the viewer's own access, so it looks the same for everyone.
        access: wallet
          ? [...organization.access, 'org:billing']
          : organization.access.filter(scope => scope !== 'org:billing'),
        openMembership: true,
        hideAiFeatures: false,
        features: [
          // Generated suggestions would come back as a fixture list, so a new chat shows the
          // fixed ones instead.
          ...organization.features.filter(feature => feature !== 'seer-chat-suggestions'),
          'seer-explorer',
          ...(hasEnoughCredits === undefined ? [] : ['token-billed-seer-enabled']),
        ],
      }}
    >
      <QueryClientProvider client={queryClient}>
        {/* Provided directly rather than through `SeerExplorerChatStateProvider`, which would
            persist the story's run over the viewer's own Explorer session. */}
        <SeerExplorerChatDispatchContext.Provider value={noopDispatch}>
          <SeerExplorerChatStateContext.Provider
            value={{
              runId: session ? RUN_ID : null,
              newChatId: 'story-chat',
              chatPrompt: null,
              chatStates: {},
              draftQuery: linkPrompt ?? null,
              linkPromptChatId: linkPrompt ? 'story-chat' : null,
              pendingRestart: null,
            }}
          >
            <PictureInPictureProvider>
              <SeerExplorerSessionsProvider>
                <Container height="720px" width="480px" borderColor="primary" radius="md">
                  <SeerExplorerContent
                    getPageReferrer={() => '/issues/'}
                    onClose={() => {}}
                    initialQuery={initialQuery}
                    appendInitialQuery={!!session}
                  />
                </Container>
              </SeerExplorerSessionsProvider>
            </PictureInPictureProvider>
          </SeerExplorerChatStateContext.Provider>
        </SeerExplorerChatDispatchContext.Provider>
      </QueryClientProvider>
    </OrganizationContext.Provider>
  );
}

const USER_QUESTION: Block = {
  id: 'user-1',
  message: {role: 'user', content: 'Why is checkout slow since this morning?'},
  timestamp: at(0),
  loading: false,
};

const SEARCH_SPANS: Block = {
  id: 'tool-1',
  message: {
    role: 'tool_use',
    content: null,
    thinking_content:
      'I should look at the slowest checkout spans and see what changed around the regression.',
    tool_calls: [
      {
        id: 'call-1',
        function: 'telemetry_live_search',
        args: JSON.stringify({
          question: 'slowest spans in POST /api/checkout/ since 08:00',
          dataset: 'spans',
          project_slugs: ['storefront'],
        }),
      },
    ],
  },
  timestamp: at(5),
  loading: false,
  tool_results: [
    {tool_call_id: 'call-1', tool_call_function: 'telemetry_live_search', content: '{}'},
  ],
  tool_links: [{kind: 'telemetry_live_search', params: {}}],
};

const INSPECT_ISSUE: Block = {
  id: 'tool-2',
  message: {
    role: 'tool_use',
    content: null,
    thinking_content:
      'Most of the time is in a database query. There is an open issue for an N+1 on the same endpoint.',
    tool_calls: [
      {
        id: 'call-2',
        function: 'get_issue_details',
        args: JSON.stringify({issue_id: '1234'}),
      },
    ],
  },
  timestamp: at(12),
  loading: false,
  tool_results: [
    {tool_call_id: 'call-2', tool_call_function: 'get_issue_details', content: '{}'},
  ],
  tool_links: [{kind: 'get_issue_details', params: {short_id: 'STOREFRONT-42'}}],
};

const ANSWER: Block = {
  id: 'assistant-1',
  message: {
    role: 'assistant',
    content: [
      'Checkout p95 went from **420ms** to **1.8s** at 08:14, right after release `2.31.0`.',
      '',
      'Nearly all of the extra time is an N+1 query in `CartSerializer` — each line item now loads its',
      'product individually. This is tracked as **STOREFRONT-42**.',
      '',
      'Prefetching `product` in the cart query should bring it back to its previous latency.',
    ].join('\n'),
  },
  timestamp: at(20),
  loading: false,
};

const ANSWER_ENDING_IN_EMBED: Block = {
  id: 'assistant-dsn',
  message: {
    role: 'assistant',
    content: [
      'Here is the DSN for **storefront**. Add it to `Sentry.init()` in the new service:',
      '',
      `{% dsn %}${JSON.stringify({value: 'https://examplePublicKey@o0.ingest.sentry.io/0'})}{% /dsn %}`,
    ].join('\n'),
  },
  timestamp: at(8),
  loading: false,
};

const ANSWER_ENDING_IN_EMBED_SESSION: Session = {
  status: 'completed',
  updated_at: at(8),
  blocks: [
    {
      id: 'user-dsn',
      message: {role: 'user', content: 'What DSN should the new checkout service use?'},
      timestamp: at(0),
      loading: false,
    },
    ANSWER_ENDING_IN_EMBED,
  ],
};

const COMPLETED_SESSION: Session = {
  status: 'completed',
  updated_at: at(20),
  blocks: [USER_QUESTION, SEARCH_SPANS, INSPECT_ISSUE, ANSWER],
};

const APPROVAL_PENDING_INPUT: PendingUserInput = {
  id: APPROVAL_ID,
  input_type: 'agent_write_approval',
  data: {required_scopes: ['alerts:write'], session_id: 'story-session'},
};

const AWAITING_APPROVAL_SESSION: Session = {
  status: 'awaiting_user_input',
  updated_at: at(70),
  pending_user_input: APPROVAL_PENDING_INPUT,
  blocks: [
    USER_QUESTION,
    SEARCH_SPANS,
    INSPECT_ISSUE,
    ANSWER,
    {
      id: 'user-2',
      message: {
        role: 'user',
        content: 'Mute the checkout latency monitor until the fix ships.',
      },
      timestamp: at(60),
      loading: false,
    },
    {
      id: 'tool-3',
      message: {
        role: 'tool_use',
        content: null,
        thinking_content: 'Updating the monitor needs write access to alerts.',
        tool_calls: [{id: 'call-3', function: 'sentry_api_execute', args: '{}'}],
      },
      timestamp: at(65),
      loading: false,
      tool_results: [
        {
          tool_call_id: 'call-3',
          tool_call_function: 'sentry_api_execute',
          content: '{% agentWriteApproval /%}',
          structuredContent: {
            agentWriteApproval: {
              inputId: APPROVAL_ID,
              requiredScopes: ['alerts:write'],
              sessionId: 'story-session',
              status: 'pending',
            },
          },
        },
      ],
      tool_links: [
        {kind: 'sentry_api_execute', params: {is_error: true, pending_approval: true}},
      ],
    },
  ],
};

const APPROVAL_REQUEST_BLOCK = AWAITING_APPROVAL_SESSION.blocks!.at(-1)!;

// The run after the user approved: the request's status line resolves, and the agent keeps
// reasoning and calling tools inside the same thinking block before answering.
const RESUMED_AFTER_APPROVAL_SESSION: Session = {
  status: 'completed',
  updated_at: at(90),
  blocks: [
    ...AWAITING_APPROVAL_SESSION.blocks!.slice(0, -1),
    {
      ...APPROVAL_REQUEST_BLOCK,
      tool_results: APPROVAL_REQUEST_BLOCK.tool_results!.map(result => ({
        ...result!,
        structuredContent: {
          agentWriteApproval: {
            inputId: APPROVAL_ID,
            requiredScopes: ['alerts:write'],
            sessionId: 'story-session',
            status: 'approved',
          },
        },
      })),
      tool_links: [{kind: 'sentry_api_execute', params: {}}],
    },
    {
      id: 'tool-4',
      message: {
        role: 'tool_use',
        content: null,
        thinking_content:
          'Access was granted. Muting the monitor until Friday, when the fix is scheduled to ship.',
        tool_calls: [
          {
            id: 'call-4',
            function: 'telemetry_live_search',
            args: JSON.stringify({
              question: 'checkout latency monitor status',
              dataset: 'issues',
              project_slugs: ['storefront'],
            }),
          },
        ],
      },
      timestamp: at(80),
      loading: false,
      tool_results: [
        {
          tool_call_id: 'call-4',
          tool_call_function: 'telemetry_live_search',
          content: '{}',
        },
      ],
      tool_links: [{kind: 'telemetry_live_search', params: {}}],
    },
    {
      id: 'assistant-2',
      message: {
        role: 'assistant',
        content:
          'Muted **Checkout p95 latency** until Friday. It will alert again after that.',
      },
      timestamp: at(90),
      loading: false,
    },
  ],
};

const AWAITING_ANSWER_SESSION: Session = {
  status: 'awaiting_user_input',
  updated_at: at(10),
  pending_user_input: {
    id: 'question-1',
    input_type: 'ask_user_question',
    data: {
      questions: [
        {
          question: 'Which environment should I look at?',
          options: [
            {label: 'production', description: 'Where the regression was reported'},
            {label: 'staging', description: 'Release 2.31.0 landed here first'},
          ],
        },
      ],
    },
  },
  blocks: [USER_QUESTION, SEARCH_SPANS],
};

// Seer ran out of credits after two tool calls. It keeps the blocks it wrote and appends a
// plain-text error block, which the chat swaps for a line saying why it stopped.
const OUT_OF_CREDITS_SESSION: Session = {
  status: 'error',
  failure_reason: 'out_of_credits',
  updated_at: at(14),
  blocks: [
    USER_QUESTION,
    SEARCH_SPANS,
    INSPECT_ISSUE,
    {
      id: 'error-1',
      message: {
        role: 'assistant',
        content:
          "Your organization doesn't have enough Seer credits for this, so I stopped here. Add credits to continue.",
      },
      timestamp: at(14),
      loading: false,
    },
  ],
};

export default Storybook.story('ChatWindow', story => {
  story('Completed conversation', () => (
    <Fragment>
      <p>
        The full Explorer chat window for a finished run: the user's question, a response
        whose reasoning and tool calls collapse into one thinking block, and the final
        answer. Data comes from fixtures, so nothing reaches the API until you send a
        message.
      </p>
      <ChatWindow session={COMPLETED_SESSION} />
    </Fragment>
  ));

  story('Answer actions', () => (
    <Fragment>
      <p>
        Hover the answer to reveal its actions: thumbs up, thumbs down, and copy. They sit
        in a row below the answer, including when it ends in a block embed (here a DSN).
        Their space stays reserved while hidden so hovering does not shift the
        conversation.
      </p>
      <ChatWindow session={ANSWER_ENDING_IN_EMBED_SESSION} />
    </Fragment>
  ));

  story('Answer actions with inline code', () => (
    <Fragment>
      <p>
        A compact answer below a thinking block ends with a long URL in inline code. Hover
        to reveal the actions below the message without covering the final line.
      </p>
      <ChatWindow
        session={{
          ...COMPLETED_SESSION,
          blocks: [
            USER_QUESTION,
            SEARCH_SPANS,
            {
              ...ANSWER,
              message: {
                role: 'assistant',
                content:
                  '`https://example.com/organizations/org-slug/explore/traces/?query=span.op%3Adb%20span.description%3ASELECT&field=count%28%29&sort=-count%28%29&statsPeriod=24h`',
              },
            },
          ],
        }}
      />
    </Fragment>
  ));

  story('Awaiting write approval', () => (
    <Fragment>
      <p>
        Seer hit a 403 on a write and paused for{' '}
        <Storybook.JSXNode name="agent_write_approval" />. The thinking block records the
        request as a status line, and the Approve/Reject prompt sits above the composer.
      </p>
      <ChatWindow session={AWAITING_APPROVAL_SESSION} />
    </Fragment>
  ));

  story('Resumed after approval', () => (
    <Fragment>
      <p>
        The same run after the user approved. The status line resolves to granted access,
        and the agent's next reasoning and tool calls follow it in the same thinking
        block.
      </p>
      <ChatWindow session={RESUMED_AFTER_APPROVAL_SESSION} />
    </Fragment>
  ));

  story('New chat', () => (
    <Fragment>
      <p>
        A new chat for an organization with credits, to compare with the out-of-credits
        stories below: the suggested questions show and the composer sends.
      </p>
      <ChatWindow session={null} hasEnoughCredits />
    </Fragment>
  ));

  story('Prompt from a link', () => (
    <Fragment>
      <p>
        A link with <code>?explorerPrompt=</code> opened a new chat with its prompt in the
        composer. Nothing is sent until the user sends it, and a warning stays up until
        then: Seer runs the prompt with the user's access, so they need to read it first.
      </p>
      <ChatWindow
        session={null}
        hasEnoughCredits
        linkPrompt="Which endpoints got slower this week, and what changed around the time they did?"
      />
    </Fragment>
  ));

  story('Out of credits in a new chat', () => (
    <Fragment>
      <p>
        The organization can't afford another message and auto-reload is off. The
        out-of-credits CTA sits right above the composer, the suggested questions are
        gone, and nothing sends: not the send button, Enter, or the /investigate command.
        Typing still works so a draft isn't lost. A question forwarded from elsewhere in
        Sentry (here, the one in the composer) waits there instead of being sent. Open
        source renders no CTA; getsentry fills it in.
      </p>
      <ChatWindow
        session={null}
        hasEnoughCredits={false}
        initialQuery="Why is checkout slow since this morning?"
        wallet={{autoReloadEnabled: false, remaining: 50, total: 1000}}
      />
    </Fragment>
  ));

  story('Out of credits in a conversation', () => (
    <Fragment>
      <p>
        The same gate partway through a conversation, for an organization that has used
        every auto-reload it allows. The transcript stays readable, the CTA sits above the
        composer, and the follow-up in the composer can't be sent until someone tops up.
      </p>
      <ChatWindow
        session={COMPLETED_SESSION}
        hasEnoughCredits={false}
        initialQuery="Open a pull request that prefetches product in the cart query."
        wallet={{autoReloadEnabled: true, remaining: 50, total: 1000}}
      />
    </Fragment>
  ));

  story('Stopped for credits', () => (
    <Fragment>
      <p>
        The organization ran out of Seer credits mid-response. The run ends with{' '}
        <code>failure_reason: out_of_credits</code>. The reasoning and tool calls Seer
        made before it stopped stay in the thinking block, and a muted line saying Seer
        stopped for credits replaces Seer's plain-text error message. There is no CTA in
        the transcript: the chat rechecks credits when a run stops for them, and the
        out-of-credits alert above the composer covers it. Open source renders no CTA;
        getsentry fills it in.
      </p>
      <ChatWindow session={OUT_OF_CREDITS_SESSION} hasEnoughCredits={false} />
    </Fragment>
  ));

  story('Awaiting an answer', () => (
    <Fragment>
      <p>
        Seer asked the user to choose between options. The question renders above the
        composer, which carries its Next/Back controls.
      </p>
      <ChatWindow session={AWAITING_ANSWER_SESSION} />
    </Fragment>
  ));
});
