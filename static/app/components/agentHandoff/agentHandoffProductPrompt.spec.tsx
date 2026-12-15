import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {AgentHandoffProductPrompt} from './agentHandoffProductPrompt';

describe('AgentHandoffProductPrompt', () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/agent-handoff/prompts/`;
  const context = {product: 'tracing' as const, projectId: 'proj-123'};
  const feedbackSource = 'traces-empty-state-test';
  const agentSteps = ['Install the Sentry CLI', 'Add tracing', 'Verify traces arrive'];
  const code = 'sntryh_example';
  const handoffId = 'a'.repeat(32);
  const copiedPrompt =
    'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim to set up tracing. Your handoff code is `sntryh_example`.';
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

  it('copies a prompt that names the product, and links to add_feature instructions', async () => {
    const mint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    const onCopySuccess = jest.fn();

    render(
      <AgentHandoffProductPrompt
        agentSteps={agentSteps}
        context={context}
        feedbackSource={feedbackSource}
        onCopySuccess={onCopySuccess}
      />,
      {organization}
    );

    expect(
      screen.queryByRole('link', {name: 'View all instructions'})
    ).not.toBeInTheDocument();
    expect(screen.getByText(/Read and follow/)).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim to set up tracing. Your handoff code is sntryh_****.'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith(handoffId));
    expect(mint).toHaveBeenCalledWith(
      url,
      expect.objectContaining({data: {context, flow: 'add_feature'}})
    );
    const item = write.mock.calls[0]![0][0] as {data: Record<string, Promise<Blob>>};
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      copiedPrompt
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
      <AgentHandoffProductPrompt
        agentSteps={agentSteps}
        context={context}
        feedbackSource={feedbackSource}
        onCopySuccess={onCopySuccess}
      />,
      {organization: experimentOrganization}
    );

    expect(screen.getByText(/Read and follow/)).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md?code=sntryh_**** verbatim to set up tracing.'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith(handoffId));
    const item = write.mock.calls[0]![0][0] as {data: Record<string, Promise<Blob>>};
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md?code=sntryh_example verbatim to set up tracing.'
    );
  });

  it('retries a failed prompt creation', async () => {
    MockApiClient.addMockResponse({url, method: 'POST', statusCode: 503});
    const onCopySuccess = jest.fn();
    render(
      <AgentHandoffProductPrompt
        agentSteps={agentSteps}
        context={context}
        feedbackSource={feedbackSource}
        onCopySuccess={onCopySuccess}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy prompt'}));

    expect(
      await screen.findByText('Unable to create your agent prompt.')
    ).toBeInTheDocument();

    MockApiClient.clearMockResponses();
    const mint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });

    await userEvent.click(screen.getByRole('button', {name: 'Retry'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith(handoffId));
    expect(mint).toHaveBeenCalledTimes(1);
    expect(
      screen.queryByText('Unable to create your agent prompt.')
    ).not.toBeInTheDocument();
  });
});
