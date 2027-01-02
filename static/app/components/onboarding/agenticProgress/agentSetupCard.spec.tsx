import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, cleanup, render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AgentHandoffFlow} from 'sentry/components/agentHandoff/types';

import {AgentSetupCard} from './agentSetupCard';
import type {AgenticProgressRun} from './types';

describe('AgentSetupCard', () => {
  const organization = OrganizationFixture();
  const run: AgenticProgressRun = {
    channelId: 'example-channel',
    clientRunId: 'example-client',
    continueUpdates: true,
    createdAt: '2026-09-30T12:00:00Z',
    expiresAt: '2026-10-01T12:00:00Z',
    runId: 'a'.repeat(32),
    runStatus: 'active',
    schemaVersion: 1,
    sequence: 1,
    stages: [],
    updatedAt: '2026-09-30T12:00:00Z',
  };

  beforeEach(() => {
    jest.useFakeTimers({advanceTimers: true});
    MockApiClient.clearMockResponses();
    class TestClipboardItem {
      constructor(public data: Record<string, Promise<Blob>>) {}
    }
    Object.assign(globalThis, {ClipboardItem: TestClipboardItem});
    Object.assign(navigator, {
      clipboard: {write: jest.fn().mockResolvedValue(undefined)},
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/agent-handoff/prompts/`,
      method: 'POST',
      body: {
        code: 'sntryh_example',
        handoffId: 'b'.repeat(32),
        expiresAt: new Date(Date.now() + 15 * 60_000).toISOString(),
      },
    });
  });

  afterEach(async () => {
    try {
      cleanup();
      await act(() => jest.runOnlyPendingTimersAsync());
    } finally {
      jest.useRealTimers();
      Reflect.deleteProperty(navigator, 'clipboard');
      Reflect.deleteProperty(globalThis, 'ClipboardItem');
    }
  });

  it('waits for the agent after the prompt is copied', async () => {
    render(
      <AgentSetupCard
        flow={AgentHandoffFlow.ONBOARDING}
        onCopyCommand={jest.fn()}
        onSelectSnippet={jest.fn()}
        run={run}
      />,
      {organization}
    );

    expect(
      screen.queryByText('Waiting for your agent to connect')
    ).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    expect(
      await screen.findByText('Waiting for your agent to connect')
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Paste the prompt into your coding agent/)
    ).toBeInTheDocument();

    act(() => jest.advanceTimersByTime(2 * 60_000));
    expect(screen.getByText(/Taking a while\?/)).toBeInTheDocument();

    act(() => jest.advanceTimersByTime(13 * 60_000));
    expect(screen.getByText('Your prompt expired')).toBeInTheDocument();
  });
});
