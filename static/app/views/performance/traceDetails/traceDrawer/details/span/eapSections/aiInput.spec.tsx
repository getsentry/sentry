import type {ComponentProps} from 'react';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {AIInputSection} from './aiInput';

const originalResizeObserver = window.ResizeObserver;

function makeAiNode(
  messages: Array<{content: unknown; role: string}> | Record<string, unknown>
): ComponentProps<typeof AIInputSection>['node'] {
  return makeAiNodeWithAttributes({'gen_ai.input.messages': JSON.stringify(messages)});
}

function makeAiNodeWithAttributes(
  attributes: Record<string, unknown>
): ComponentProps<typeof AIInputSection>['node'] {
  return {
    id: 'span-id',
    attributes: {'gen_ai.operation.type': 'chat', ...attributes},
    value: {project_id: 1},
  } as unknown as ComponentProps<typeof AIInputSection>['node'];
}

class MockResizeObserver {
  callback: ResizeObserverCallback;

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback;
  }

  observe(element: Element) {
    this.callback(
      [
        {
          target: element,
          contentBoxSize: [{blockSize: 300, inlineSize: 0}],
        } as unknown as ResizeObserverEntry,
      ],
      this
    );
  }

  disconnect() {}

  unobserve() {}
}

describe('AIInputSection', () => {
  afterEach(() => {
    window.ResizeObserver = originalResizeObserver;
  });

  it('renders system prompt without a nested disclosure while keeping user messages visible', () => {
    render(
      <AIInputSection
        node={makeAiNode([
          {role: 'system', content: 'System prompt'},
          {role: 'user', content: 'User message'},
        ])}
      />
    );

    expect(screen.getByText('User message')).toBeVisible();
    expect(screen.getByText('System prompt')).toBeVisible();
    expect(screen.queryByRole('button', {name: 'System'})).not.toBeInTheDocument();
  });

  it('clips structured system prompts with show more', () => {
    window.ResizeObserver = MockResizeObserver;

    render(
      <AIInputSection
        node={makeAiNode([
          {role: 'system', content: {instructions: ['Be concise'], priority: 'high'}},
        ])}
      />
    );

    expect(screen.getByText('instructions')).toBeVisible();
    expect(screen.getByRole('button', {name: 'Show More'})).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'System'})).not.toBeInTheDocument();
  });

  it('unwraps structured system instructions to extract text', () => {
    render(
      <AIInputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.system_instructions': JSON.stringify([
            {
              type: 'text',
              content: 'You are Seer, a powerful AI assistant built by Sentry.',
            },
          ]),
        })}
      />
    );

    expect(
      screen.getByText('You are Seer, a powerful AI assistant built by Sentry.')
    ).toBeVisible();
  });

  it('appends system instructions to the system message', () => {
    render(
      <AIInputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.input.messages': JSON.stringify([
            {role: 'system', content: 'You are a geography assistant.'},
            {role: 'user', content: 'User message'},
          ]),
          'gen_ai.system_instructions': JSON.stringify([
            {type: 'text', content: 'Answer in one sentence.'},
          ]),
        })}
      />
    );

    expect(screen.getAllByText('system')).toHaveLength(1);
    expect(screen.getByText(/You are a geography assistant\./)).toBeVisible();
    expect(screen.getByText(/Answer in one sentence\./)).toBeVisible();
  });

  it('does not repeat system instructions the system message already has', () => {
    render(
      <AIInputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.input.messages': JSON.stringify([
            {role: 'system', content: 'Answer in one sentence.'},
          ]),
          'gen_ai.system_instructions': 'Answer in one sentence.',
        })}
      />
    );

    expect(screen.getByText('Answer in one sentence.')).toBeVisible();
  });

  it('renders Code Mode input with its summary', async () => {
    const code = 'for x in range(3):\n    print(x)';
    MockApiClient.addMockResponse({
      url: '/projects/org-slug/1/ai/code-explanation/',
      method: 'POST',
      body: {summary: 'Print numbers in a loop'},
      match: [MockApiClient.matchData({code, language: 'python'})],
    });
    render(
      <AIInputSection
        node={makeAiNodeWithAttributes({
          'gen_ai.operation.type': 'tool',
          'gen_ai.tool.name': 'execute_code',
          'gen_ai.tool.call.arguments': JSON.stringify({code, language: 'python'}),
        })}
      />
    );

    expect(screen.getByRole('region', {name: 'Summary'})).toHaveAttribute(
      'aria-busy',
      'true'
    );
    expect(await screen.findByText('Print numbers in a loop')).toBeInTheDocument();
    expect(screen.getByText('python')).toBeInTheDocument();
    expect(
      screen.getByText(
        (_, element) => element?.tagName === 'CODE' && element.textContent === code
      )
    ).toBeInTheDocument();
  });
});
