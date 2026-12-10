import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import * as Storybook from 'sentry/stories';
import {
  InvestigationFixtureApi,
  investigationExecutionFixtureKey,
} from 'sentry/views/investigations/__stories__/investigationFixtureApi';
import {
  InvestigationBlockExecutionFixture,
  InvestigationBlockFixture,
  InvestigationDetailFixture,
  InvestigationExecutionDetailFixture,
  InvestigationQueryOutputFixture,
  InvestigationTranscriptBlockFixture,
} from 'sentry/views/investigations/fixtures';
import type {CallRecord} from 'sentry/views/seerExplorer/types';

import {InvestigationNotebookBlock} from './block';

const notRunBlock = InvestigationBlockFixture({
  id: 'not-run-block',
  position: 1,
  title: 'Not run',
  content: '',
  generationPrompt: 'Summarize the current evidence.',
});
const availableBlock = InvestigationBlockFixture({
  id: 'available-block',
  position: 2,
  title: 'Available output',
  content: '',
  outputStatus: 'available',
  output: {
    schemaVersion: 1,
    markdown: 'The latest deploy is correlated with the start of the regression.',
  },
});
const restrictedBlock = InvestigationBlockFixture({
  id: 'restricted-block',
  position: 3,
  title: 'Restricted output',
  content: '',
  outputStatus: 'restricted',
});
const completedBlock = InvestigationBlockFixture({
  id: 'completed-block',
  position: 4,
  title: 'Completed',
  content: '',
  outputStatus: 'completed',
  output: {
    schemaVersion: 1,
    markdown: 'Connection acquisition accounts for 71% of the added latency.',
  },
  currentExecution: InvestigationBlockExecutionFixture({id: 'completed-block-run'}),
});
const preRunInvestigation = InvestigationDetailFixture({
  id: 'block-pre-run-states',
  blocks: [notRunBlock, availableBlock, restrictedBlock, completedBlock],
});

const pendingExecutionId = 'pending-block-run';
const runningExecutionId = 'running-block-run';
const stoppingExecutionId = 'stopping-block-run';
const pendingBlock = InvestigationBlockFixture({
  id: 'pending-block',
  title: 'Pending execution',
  content: '',
  outputStatus: 'pending',
  currentExecution: InvestigationBlockExecutionFixture({
    id: pendingExecutionId,
    status: 'pending',
    startedAt: null,
    completedAt: null,
  }),
});
const runningBlock = InvestigationBlockFixture({
  id: 'running-block',
  position: 1,
  title: 'Running execution',
  content: '',
  outputStatus: 'running',
  currentExecution: InvestigationBlockExecutionFixture({
    id: runningExecutionId,
    status: 'running',
    completedAt: null,
  }),
});
const stoppingBlock = InvestigationBlockFixture({
  id: 'stopping-block',
  position: 2,
  title: 'Stopping execution',
  content: '',
  outputStatus: 'stopping',
  currentExecution: InvestigationBlockExecutionFixture({
    id: stoppingExecutionId,
    status: 'stopping',
    completedAt: null,
  }),
});
const activeInvestigation = InvestigationDetailFixture({
  id: 'block-active-states',
  blocks: [pendingBlock, runningBlock, stoppingBlock],
});

const completedPanelExecutionId = 'completed-panel-run';
const failedPanelExecutionId = 'failed-panel-run';
const cancelledPanelExecutionId = 'cancelled-panel-run';
const completedPanelBlock = InvestigationBlockFixture({
  id: 'completed-panel-block',
  title: 'Completed agent activity',
  content: '',
  outputStatus: 'running',
  currentExecution: InvestigationBlockExecutionFixture({
    id: completedPanelExecutionId,
    status: 'running',
    completedAt: null,
  }),
});
const failedPanelBlock = InvestigationBlockFixture({
  id: 'failed-panel-block',
  position: 1,
  title: 'Failed agent activity',
  content: '',
  outputStatus: 'running',
  currentExecution: InvestigationBlockExecutionFixture({
    id: failedPanelExecutionId,
    status: 'running',
    completedAt: null,
  }),
});
const cancelledPanelBlock = InvestigationBlockFixture({
  id: 'cancelled-panel-block',
  position: 2,
  title: 'Cancelled agent activity',
  content: '',
  outputStatus: 'running',
  currentExecution: InvestigationBlockExecutionFixture({
    id: cancelledPanelExecutionId,
    status: 'running',
    completedAt: null,
  }),
});
const terminalPanelInvestigation = InvestigationDetailFixture({
  id: 'block-terminal-panels',
  blocks: [completedPanelBlock, failedPanelBlock, cancelledPanelBlock],
});

const QUERY_TABLE =
  '| Span id | Duration (ms) |\n| --- | ---: |\n| 8e8dfa084777de00 | 1490.45 |\n| be478bc8e2a904ae | 1414.67 |';
const queryResultBlocks = [
  {id: 'bare-table-query', title: 'Bare table', tableMarkdown: QUERY_TABLE},
  {
    id: 'prose-table-query',
    title: 'Prose above the table',
    tableMarkdown: `Slowest **checkout** transactions in the breach window, sorted by duration.\n\n${QUERY_TABLE}`,
  },
  {
    id: 'surrounded-table-query',
    title: 'Prose around the table',
    tableMarkdown: `Top spans by duration.\n\n${QUERY_TABLE}\n\nNo sampled row has a profile attached.`,
  },
].map(({id, title, tableMarkdown}, position) =>
  InvestigationBlockFixture({
    id,
    position,
    kind: 'query',
    title,
    content: '',
    display: {type: 'table'},
    outputStatus: 'completed',
    output: InvestigationQueryOutputFixture({tableMarkdown}),
    currentExecution: InvestigationBlockExecutionFixture({id: `${id}-run`}),
  })
);
const queryResultInvestigation = InvestigationDetailFixture({
  id: 'block-query-results',
  blocks: queryResultBlocks,
});

const uncommentedTextBlock = InvestigationBlockFixture({
  id: 'uncommented-text-block',
  title: 'Working theory',
  content: '',
  outputStatus: 'completed',
  output: {
    schemaVersion: 1,
    markdown:
      'The eu-west-1 PDF workers scaled down at 13:38, so exports queue behind the remaining workers until they time out.',
  },
  currentExecution: InvestigationBlockExecutionFixture({id: 'uncommented-text-run'}),
});
const commentedTextBlock = InvestigationBlockFixture({
  ...uncommentedTextBlock,
  id: 'commented-text-block',
  position: 1,
  currentExecution: InvestigationBlockExecutionFixture({id: 'commented-text-run'}),
});
const commentedQueryBlock = InvestigationBlockFixture({
  ...queryResultBlocks[0]!,
  id: 'commented-query-block',
  position: 2,
  title: 'Slowest checkout spans',
  currentExecution: InvestigationBlockExecutionFixture({id: 'commented-query-run'}),
});
const commentButtonInvestigation = InvestigationDetailFixture({
  id: 'block-comment-button',
  blocks: [uncommentedTextBlock, commentedTextBlock, commentedQueryBlock],
});

const toolActivityExecutionId = 'tool-activity-run';
// Relative to when the story loads, so the running clocks read in seconds.
const secondsAgo = (seconds: number) =>
  new Date(Date.now() - seconds * 1000).toISOString();
const toolActivityBlock = InvestigationBlockFixture({
  id: 'tool-activity-block',
  title: 'Which issue to fix first',
  content: 'Both issues come from the checkout test suite.',
  outputStatus: 'running',
  currentExecution: InvestigationBlockExecutionFixture({
    id: toolActivityExecutionId,
    status: 'running',
    startedAt: secondsAgo(42),
    completedAt: null,
  }),
});
const toolActivityInvestigation = InvestigationDetailFixture({
  id: 'block-tool-activity',
  blocks: [toolActivityBlock],
});

function issueCall(
  id: number,
  issueId: string,
  title: string,
  overrides: Partial<CallRecord> = {}
): CallRecord {
  return {
    id,
    kind: 'api',
    method: 'GET',
    // Seer's record of a request it made, not a URL anything here requests.
    // eslint-disable-next-line @sentry/no-relative-api-url
    path: '/api/0/organizations/{organization_id_or_slug}/issues/{issue_id}/',
    // eslint-disable-next-line @sentry/no-relative-api-url
    resolved_path: `/api/0/organizations/org-slug/issues/${issueId}/`,
    path_params: {organization_id_or_slug: 'org-slug', issue_id: issueId},
    status: 200,
    title,
    ...overrides,
  };
}

function codeModeStep(
  id: string,
  timestamp: string,
  thinking: string,
  calls: CallRecord[] | null
) {
  return InvestigationTranscriptBlockFixture({
    id,
    timestamp,
    loading: calls === null,
    message: {
      role: 'tool_use',
      content: null,
      thinking_content: thinking,
      tool_calls: [{id: `${id}-execute`, function: 'sentry_api_execute', args: '{}'}],
    },
    toolResults: calls
      ? [
          {
            tool_call_id: `${id}-execute`,
            tool_call_function: 'sentry_api_execute',
            content: '',
            structuredContent: {calls},
          },
        ]
      : null,
  });
}

export default Storybook.story('Investigations — Blocks', story => {
  story('Pre-run and terminal output states', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-pre-run"
      details={[preRunInvestigation]}
    >
      <Stack gap="2xl">
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Not run
          </Heading>
          <InvestigationNotebookBlock
            block={notRunBlock}
            canRun
            investigation={preRunInvestigation}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Available
          </Heading>
          <InvestigationNotebookBlock
            block={availableBlock}
            canRun
            investigation={preRunInvestigation}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Restricted
          </Heading>
          <InvestigationNotebookBlock
            block={restrictedBlock}
            canRun={false}
            investigation={preRunInvestigation}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Completed
          </Heading>
          <InvestigationNotebookBlock
            block={completedBlock}
            canRun
            investigation={preRunInvestigation}
          />
        </Stack>
      </Stack>
    </InvestigationFixtureApi>
  ));

  story('Pending, running, and stopping executions', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-active"
      details={[activeInvestigation]}
      executions={{
        [investigationExecutionFixtureKey(pendingBlock.id, pendingExecutionId)]:
          InvestigationExecutionDetailFixture({
            id: pendingExecutionId,
            status: 'pending',
            blocks: [],
          }),
        [investigationExecutionFixtureKey(runningBlock.id, runningExecutionId)]:
          InvestigationExecutionDetailFixture({
            id: runningExecutionId,
            status: 'running',
            partialMarkdown:
              'The query is scanning checkout transactions from the breach window…',
            blocks: [
              InvestigationTranscriptBlockFixture({
                id: 'running-block-step',
                loading: true,
                message: {
                  role: 'assistant',
                  content: 'Comparing checkout spans before and after the deploy…',
                },
              }),
            ],
          }),
        [investigationExecutionFixtureKey(stoppingBlock.id, stoppingExecutionId)]:
          InvestigationExecutionDetailFixture({
            id: stoppingExecutionId,
            status: 'stopping',
            partialMarkdown: 'Preserving the evidence collected before the stop request.',
            blocks: [
              InvestigationTranscriptBlockFixture({
                id: 'stopping-block-step',
                message: {
                  role: 'assistant',
                  content: 'Stopping after the current query finishes…',
                },
              }),
            ],
          }),
      }}
    >
      <Stack gap="2xl">
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Pending
          </Heading>
          <InvestigationNotebookBlock
            block={pendingBlock}
            canRun
            investigation={activeInvestigation}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Running
          </Heading>
          <InvestigationNotebookBlock
            block={runningBlock}
            canRun
            investigation={activeInvestigation}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Stopping
          </Heading>
          <InvestigationNotebookBlock
            block={stoppingBlock}
            canRun
            investigation={activeInvestigation}
          />
        </Stack>
      </Stack>
    </InvestigationFixtureApi>
  ));

  story('Completed, failed, and cancelled agent activity', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-terminal-panels"
      details={[terminalPanelInvestigation]}
      executions={{
        [investigationExecutionFixtureKey(
          completedPanelBlock.id,
          completedPanelExecutionId
        )]: InvestigationExecutionDetailFixture({
          id: completedPanelExecutionId,
          status: 'completed',
          partialMarkdown:
            'The checkout regression begins four minutes after the deploy and is isolated to database connection acquisition.',
          transcriptTruncated: true,
          blocks: [
            InvestigationTranscriptBlockFixture({
              id: 'hidden-investigation-context',
              message: {
                role: 'user',
                content:
                  '<investigation_context>Internal notebook context</investigation_context>',
              },
            }),
            InvestigationTranscriptBlockFixture({
              id: 'completed-tool-step',
              timestamp: '2026-08-17T10:00:03Z',
              message: {
                role: 'tool_use',
                content: null,
                tool_calls: [
                  {
                    id: 'checkout-span-search',
                    function: 'telemetry_live_search',
                    args: '{"query":"transaction:POST /api/checkout"}',
                  },
                ],
              },
              toolResults: [
                {
                  tool_call_id: 'checkout-span-search',
                  tool_call_function: 'telemetry_live_search',
                  content: '{"event_count":18402,"p95_ms":1840}',
                },
              ],
            }),
            InvestigationTranscriptBlockFixture({
              id: 'completed-conclusion',
              timestamp: '2026-08-17T10:00:07Z',
              message: {
                role: 'assistant',
                content:
                  'Connection acquisition accounts for 71% of the added checkout latency.',
              },
            }),
          ],
        }),
        [investigationExecutionFixtureKey(failedPanelBlock.id, failedPanelExecutionId)]:
          InvestigationExecutionDetailFixture({
            id: failedPanelExecutionId,
            status: 'failed',
            blocks: [],
            error: {
              code: 'query_timeout',
              message: 'The span comparison exceeded the 90 second query limit.',
            },
          }),
        [investigationExecutionFixtureKey(
          cancelledPanelBlock.id,
          cancelledPanelExecutionId
        )]: InvestigationExecutionDetailFixture({
          id: cancelledPanelExecutionId,
          status: 'cancelled',
          partialMarkdown: 'Preserved evidence from the completed regional query.',
          blocks: [
            InvestigationTranscriptBlockFixture({
              id: 'cancelled-panel-step',
              message: {
                role: 'assistant',
                content: 'The run stopped before the release comparison completed.',
              },
            }),
          ],
        }),
      }}
    >
      <Stack gap="2xl">
        <InvestigationNotebookBlock
          block={completedPanelBlock}
          canRun
          investigation={terminalPanelInvestigation}
        />
        <InvestigationNotebookBlock
          block={failedPanelBlock}
          canRun
          investigation={terminalPanelInvestigation}
        />
        <InvestigationNotebookBlock
          block={cancelledPanelBlock}
          canRun
          investigation={terminalPanelInvestigation}
        />
      </Stack>
    </InvestigationFixtureApi>
  ));

  story('Agent activity with tool calls', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-tool-activity"
      details={[toolActivityInvestigation]}
      executions={{
        [investigationExecutionFixtureKey(toolActivityBlock.id, toolActivityExecutionId)]:
          InvestigationExecutionDetailFixture({
            id: toolActivityExecutionId,
            status: 'running',
            blocks: [
              codeModeStep(
                'look-at-both',
                secondsAgo(40),
                'The user wants to know which of two checkout test issues to fix first. I should look at both before comparing them.',
                [
                  issueCall(1, 'JEST-2ZD3', 'Retrieving issue JEST-2ZD3'),
                  issueCall(
                    2,
                    'JEST-2ZD3',
                    'Retrieving latest event for issue JEST-2ZD3'
                  ),
                  issueCall(3, 'JEST-2ZN8', 'Retrieving issue JEST-2ZN8', {status: 404}),
                  issueCall(4, 'JEST-2Z8N', 'Retrieving issue JEST-2Z8N'),
                ]
              ),
              codeModeStep(
                'latest-events',
                secondsAgo(9),
                'The second short ID was a typo. Now I will compare the latest events of both issues.',
                null
              ),
            ],
          }),
      }}
    >
      <InvestigationNotebookBlock
        block={toolActivityBlock}
        canRun
        investigation={toolActivityInvestigation}
      />
    </InvestigationFixtureApi>
  ));

  story('Comment button', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-comment-button"
      details={[commentButtonInvestigation]}
    >
      <Stack gap="2xl">
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            No comments, shown on hover
          </Heading>
          <InvestigationNotebookBlock
            block={uncommentedTextBlock}
            canRun
            investigation={commentButtonInvestigation}
            onComment={() => {}}
          />
        </Stack>
        <Stack gap="sm" padding="lg" borderColor="primary" radius="md">
          <Heading as="h3" size="md">
            Has comments, always shown
          </Heading>
          <InvestigationNotebookBlock
            block={commentedTextBlock}
            canRun
            commentCount={2}
            investigation={commentButtonInvestigation}
            onComment={() => {}}
          />
          <InvestigationNotebookBlock
            block={commentedQueryBlock}
            canRun
            commentCount={3}
            investigation={commentButtonInvestigation}
            onComment={() => {}}
          />
        </Stack>
      </Stack>
    </InvestigationFixtureApi>
  ));

  story('Query results', () => (
    <InvestigationFixtureApi
      organizationSlug="storybook-investigation-block-query-results"
      details={[queryResultInvestigation]}
    >
      <Stack gap="2xl">
        {queryResultBlocks.map(block => (
          <InvestigationNotebookBlock
            key={block.id}
            block={block}
            canRun
            investigation={queryResultInvestigation}
          />
        ))}
      </Stack>
    </InvestigationFixtureApi>
  ));
});
