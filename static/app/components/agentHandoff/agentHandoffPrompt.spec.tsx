import {Fragment} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {AgentHandoffPrompt} from './agentHandoffPrompt';
import {AgentHandoffFlow} from './types';

describe('AgentHandoffPrompt', () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/agent-handoff/prompts/`;
  const context = {runId: 'a'.repeat(32)};
  const feedbackSource = 'agent-handoff-prompt-test';
  const code = 'sntryh_example';
  const handoffId = 'a'.repeat(32);
  const prompt =
    'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim. Your handoff code is `sntryh_example`.';
  const write = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();
    class TestClipboardItem {
      constructor(public data: Record<string, Promise<Blob>>) {}
    }
    Object.assign(globalThis, {ClipboardItem: TestClipboardItem});
    write.mockResolvedValue(undefined);
    Object.assign(navigator, {clipboard: {write}});
  });

  afterEach(() => {
    jest.restoreAllMocks();
    Reflect.deleteProperty(navigator, 'clipboard');
    Reflect.deleteProperty(globalThis, 'ClipboardItem');
  });

  it('copies an agent prompt', async () => {
    const mint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    const onCopySuccess = jest.fn();

    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
        onCopySuccess={onCopySuccess}
      />,
      {organization}
    );

    expect(screen.getByText(/Read and follow/)).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim. Your handoff code is sntryh_****.'
    );
    expect(
      screen.getByRole('link', {
        name: 'https://sentry-jest-tests.example.com/agent-handoff.md',
      })
    ).toHaveAttribute('href', 'https://sentry-jest-tests.example.com/agent-handoff.md');
    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledTimes(1));
    expect(onCopySuccess).toHaveBeenCalledWith(handoffId);
    expect(mint).toHaveBeenCalledWith(
      url,
      expect.objectContaining({data: {context, flow: 'onboarding'}})
    );
    const item = write.mock.calls[0]![0][0] as {data: Record<string, Promise<Blob>>};
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      prompt
    );
  });

  it('puts the code in the guide URL for the experiment group', async () => {
    const experimentOrganization = OrganizationFixture({
      features: ['agent-handoff-code-in-guide-url-experiment'],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${experimentOrganization.slug}/agent-handoff/prompts/`,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    const onCopySuccess = jest.fn();

    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
        onCopySuccess={onCopySuccess}
      />,
      {organization: experimentOrganization}
    );

    expect(screen.getByText(/Read and follow/)).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md?code=sntryh_**** verbatim.'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith(handoffId));
    const item = write.mock.calls[0]![0][0] as {data: Record<string, Promise<Blob>>};
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md?code=sntryh_example verbatim.'
    );
  });

  it('selects the masked prompt on pointer down', async () => {
    const onSelect = jest.fn();
    render(
      <Fragment>
        <input aria-label="Prior input" />
        <AgentHandoffPrompt
          context={context}
          feedbackSource={feedbackSource}
          flow={AgentHandoffFlow.ONBOARDING}
          onSelect={onSelect}
        />
      </Fragment>,
      {organization}
    );

    screen.getByRole('textbox', {name: 'Prior input'}).focus();

    await userEvent.click(screen.getByText('sntryh_****'));

    expect(onSelect).toHaveBeenCalledTimes(1);
    expect(document.activeElement?.textContent).toContain('sntryh_****');
    expect(window.getSelection()?.toString()).toContain('sntryh_****');
    expect(screen.getByText('sntryh_****')).toHaveAttribute('data-selected', 'true');

    await userEvent.click(screen.getByRole('textbox', {name: 'Prior input'}));

    expect(screen.getByText('sntryh_****')).not.toHaveAttribute('data-selected');
  });

  it('does not select the prompt when its guide link is clicked', async () => {
    const onSelect = jest.fn();
    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
        onSelect={onSelect}
      />,
      {organization}
    );

    await userEvent.click(
      screen.getByRole('link', {
        name: 'https://sentry-jest-tests.example.com/agent-handoff.md',
      })
    );

    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getByText('sntryh_****')).not.toHaveAttribute('data-selected');
  });

  it('retries a failed prompt creation with a fresh code', async () => {
    const failedMint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      statusCode: 503,
      body: {detail: 'Unavailable'},
    });
    const onCopySuccess = jest.fn();
    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
        onCopySuccess={onCopySuccess}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    expect(
      await screen.findByText('Unable to create your agent prompt.')
    ).toBeInTheDocument();
    expect(failedMint).toHaveBeenCalledTimes(1);

    MockApiClient.clearMockResponses();
    const {promise: mintDelay, resolve: finishMint} = Promise.withResolvers<void>();
    const retriedMint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      asyncDelay: mintDelay,
      body: {
        code: 'sntryh_retried',
        handoffId: 'b'.repeat(32),
        expiresAt: new Date(Date.now() + 300_000).toISOString(),
      },
    });

    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    // The error stays up with a busy Retry button until the retry settles.
    expect(screen.getByText('Unable to create your agent prompt.')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Retry'})).toHaveAttribute(
      'aria-busy',
      'true'
    );

    finishMint();

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith('b'.repeat(32)));
    expect(retriedMint).toHaveBeenCalledTimes(1);
    expect(
      screen.queryByText('Unable to create your agent prompt.')
    ).not.toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();
    const item = write.mock.lastCall![0][0] as {data: Record<string, Promise<Blob>>};
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim. Your handoff code is `sntryh_retried`.'
    );
  });

  it('shows the error again when a retry fails', async () => {
    const mint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      statusCode: 503,
      body: {detail: 'Unavailable'},
    });
    const onCopySuccess = jest.fn();
    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
        onCopySuccess={onCopySuccess}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Retry'}));

    await waitFor(() => expect(mint).toHaveBeenCalledTimes(2));
    expect(
      await screen.findByText('Unable to create your agent prompt.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Retry'})).not.toHaveAttribute(
      'aria-busy',
      'true'
    );
    expect(onCopySuccess).not.toHaveBeenCalled();
  });

  it('explains when a selected prompt is copied before its context is ready', async () => {
    const {rerender} = render(
      <AgentHandoffPrompt
        context={null}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
      />,
      {organization}
    );

    fireEvent.copy(screen.getByText('sntryh_****'));

    expect(
      await screen.findByText('Your agent prompt is still being prepared.')
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Retry'})).not.toBeInTheDocument();

    rerender(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
      />
    );

    expect(screen.getByRole('button', {name: 'Retry'})).toBeInTheDocument();
  });
});
