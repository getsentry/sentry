import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  buildConversationNodes,
  type ConversationApiSpan,
} from 'sentry/views/explore/conversations/hooks/useConversation';

import {conversationToAtif} from './conversationAtif';

const CONVERSATION_ID = 'conv-1';

function spanFixture(
  span: Partial<ConversationApiSpan> & {span_id: string},
  start: number,
  finish: number
): ConversationApiSpan {
  return {
    'gen_ai.conversation.id': CONVERSATION_ID,
    'gen_ai.operation.type': 'ai_client',
    parent_span: '',
    project: 'test-project',
    'project.id': 1,
    'span.name': 'span',
    'span.status': 'ok',
    trace: 'trace-1',
    'precise.start_ts': start,
    'precise.finish_ts': finish,
    ...span,
  };
}

function exportSpans(spans: ConversationApiSpan[]): any[] {
  const exported = conversationToAtif({
    ...buildConversationNodes(spans, {organization: OrganizationFixture()}),
    conversationId: CONVERSATION_ID,
    title: 'Fix checkout',
  });
  return exported
    .trimEnd()
    .split('\n')
    .map(line => JSON.parse(line));
}

function getSteps(records: any[], trajectoryId: string): any[] {
  return records
    .filter(record => record.type === 'step' && record.trajectory_id === trajectoryId)
    .map(record => record.step);
}

const user = (content: string) => JSON.stringify([{role: 'user', content}]);
const assistant = (content: string) => JSON.stringify([{role: 'assistant', content}]);

describe('conversationToAtif', () => {
  it('puts tool calls on the LLM call that made them', () => {
    const records = exportSpans([
      spanFixture(
        {
          span_id: 'agent',
          'gen_ai.operation.type': 'agent',
          'gen_ai.agent.name': 'fixer',
        },
        0,
        10
      ),
      spanFixture(
        {
          span_id: 'llm-1',
          parent_span: 'agent',
          'gen_ai.system_instructions': 'Be brief.',
          'gen_ai.request.model': 'model-a',
          'gen_ai.input.messages': user('Why does checkout fail?'),
          'gen_ai.output.messages': assistant('Looking at the logs.'),
          'gen_ai.usage.input_tokens': 100,
          'gen_ai.usage.output_tokens': 20,
          'gen_ai.usage.cache_read.input_tokens': 60,
          'gen_ai.cost.total_tokens': 0.25,
        },
        1,
        2
      ),
      spanFixture(
        {
          span_id: 'tool-1',
          parent_span: 'agent',
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.name': 'search_logs',
          'gen_ai.tool.call.arguments': '{"query":"checkout"}',
          'gen_ai.tool.call.result': 'KeyError',
          'span.status': 'internal_error',
        },
        3,
        4
      ),
      spanFixture(
        {
          span_id: 'llm-2',
          parent_span: 'agent',
          'gen_ai.request.model': 'model-a',
          // LLM calls resend the history, which must not repeat the user step.
          'gen_ai.input.messages': JSON.stringify([
            {role: 'user', content: 'Why does checkout fail?'},
            {role: 'assistant', content: 'Looking at the logs.'},
          ]),
          'gen_ai.output.messages': assistant('A key is missing.'),
          'gen_ai.usage.input_tokens': 150,
          'gen_ai.usage.output_tokens': 30,
          'gen_ai.cost.total_tokens': 0.5,
        },
        5,
        6
      ),
    ]);

    expect(records.map(record => record.type)).toEqual([
      'meta',
      'session',
      'trajectory',
      'step',
      'step',
      'step',
    ]);
    expect(records[2].trajectory).toMatchObject({
      agent: {name: 'fixer', model: {name: 'model-a'}, system_instructions: 'Be brief.'},
      step_count: 3,
      final_metrics: {
        total_input_tokens: 250,
        total_output_tokens: 50,
        total_cache_read_tokens: 60,
        total_cost_usd: 0.75,
        total_llm_calls: 2,
      },
    });

    const steps = getSteps(records, `${CONVERSATION_ID}#fixer`);
    expect(steps.map(step => step.source)).toEqual(['user', 'agent', 'agent']);
    expect(steps[1]).toMatchObject({
      step_id: 2,
      end_time: '1970-01-01T00:00:04.000Z',
      content: [
        {type: 'text', text: 'Looking at the logs.'},
        {type: 'action', action_id: 'tool-1'},
      ],
      actions: [
        {
          action_id: 'tool-1',
          name: 'search_logs',
          arguments: {query: 'checkout'},
          output: [{type: 'text', text: 'KeyError'}],
          errored: true,
        },
      ],
      extensions: {'io.sentry': {trace_id: 'trace-1', span_id: 'llm-1'}},
    });
    expect(steps[2].actions).toBeUndefined();
  });

  it('exports a sub-agent as a child trajectory linked to the tool that ran it', () => {
    const records = exportSpans([
      spanFixture({span_id: 'agent', 'gen_ai.operation.type': 'agent'}, 0, 10),
      spanFixture({span_id: 'llm-1', parent_span: 'agent'}, 1, 2),
      spanFixture(
        {
          span_id: 'tool-1',
          parent_span: 'agent',
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.name': 'delegate',
        },
        3,
        8
      ),
      spanFixture(
        {
          span_id: 'sub-agent',
          parent_span: 'tool-1',
          'gen_ai.operation.type': 'agent',
          'gen_ai.agent.name': 'researcher',
          'gen_ai.input.messages': user('Find the bug'),
          'gen_ai.output.messages': assistant('Found it'),
        },
        4,
        7
      ),
      spanFixture({span_id: 'sub-llm', parent_span: 'sub-agent'}, 5, 6),
    ]);

    const [root, child] = records.filter(record => record.type === 'trajectory');
    expect(root.trajectory.child_trajectory_ids).toEqual(['sub-agent']);
    expect(child).toMatchObject({
      trajectory_id: 'sub-agent',
      trajectory: {
        agent: {name: 'researcher'},
        parent_trajectory_id: `${CONVERSATION_ID}#unknown`,
        parent_reason: 'subagent',
        parent_action_id: 'tool-1',
        parent_step_id: 1,
        ancestor_trajectory_ids: [`${CONVERSATION_ID}#unknown`],
        trajectory_depth: 1,
        start_time: '1970-01-01T00:00:05.000Z',
      },
    });
    expect(
      getSteps(records, `${CONVERSATION_ID}#unknown`)[0].actions[0].canonical
    ).toEqual({
      type: 'subagent',
      subagent: {trajectory_id: 'sub-agent', agent_name: 'researcher'},
    });
    // This SDK reports messages on the agent span instead of its LLM call.
    expect(getSteps(records, 'sub-agent').map(step => step.content[0].text)).toEqual([
      'Find the bug',
      'Found it',
    ]);
  });

  it('keeps the runs of different agents apart when the main agent span is missing', () => {
    const records = exportSpans([
      spanFixture({span_id: 'llm-1', 'gen_ai.agent.name': 'fixer'}, 1, 2),
      spanFixture(
        {
          span_id: 'tool-1',
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.name': 'delegate',
        },
        3,
        8
      ),
      spanFixture(
        {
          span_id: 'sub-agent',
          parent_span: 'tool-1',
          'gen_ai.operation.type': 'agent',
          'gen_ai.agent.name': 'reviewer',
        },
        4,
        7
      ),
      spanFixture(
        {span_id: 'sub-llm', parent_span: 'sub-agent', 'gen_ai.agent.name': 'fixer'},
        5,
        6
      ),
      spanFixture({span_id: 'title-llm', 'gen_ai.agent.name': 'title-writer'}, 9, 10),
    ]);

    expect(
      records
        .filter(record => record.type === 'trajectory')
        .map(({trajectory_id, trajectory}) => [
          trajectory_id,
          trajectory.agent.name,
          trajectory.parent_action_id,
        ])
    ).toEqual([
      ['conv-1#fixer', 'fixer', undefined],
      ['sub-agent', 'reviewer', 'tool-1'],
      ['conv-1#title-writer', 'title-writer', undefined],
    ]);
  });

  it('marks scrubbed values and leaves out values that were not captured', () => {
    const records = exportSpans([
      spanFixture(
        {
          span_id: 'llm-1',
          'gen_ai.input.messages': '[Filtered]',
          'gen_ai.usage.input_tokens': 10,
          'gen_ai.cost.total_tokens': 0.25,
        },
        1,
        2
      ),
      spanFixture({span_id: 'llm-2'}, 3, 4),
      spanFixture(
        {
          span_id: 'tool-1',
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.call.arguments': '[Filtered]',
        },
        5,
        6
      ),
      spanFixture({span_id: 'embed', 'gen_ai.operation.name': 'embeddings'}, 7, 8),
      spanFixture({span_id: 'rerank', 'gen_ai.operation.name': 'rerank'}, 9, 10),
    ]);

    const [userStep, , lastStep] = getSteps(records, `${CONVERSATION_ID}#unknown`);
    expect(userStep.content[0].modified_fields).toEqual({
      text: {redactions: [{strategy: 'masked'}]},
    });
    expect(lastStep.metrics).toEqual({duration_ms: 1000});
    expect(lastStep.actions[0]).not.toHaveProperty('arguments');
    expect(lastStep.actions[0].modified_fields).toEqual({
      arguments: {redactions: [{strategy: 'omitted'}]},
    });
    // One LLM call has no cost, so a total would be wrong.
    expect(records[1].session.final_metrics).not.toHaveProperty('total_cost_usd');
    expect(records[0].meta.extensions).toEqual({'io.sentry': {omitted_span_count: 2}});
  });
});
