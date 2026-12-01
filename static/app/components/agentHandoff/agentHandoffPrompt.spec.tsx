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

  it('copies an agent prompt with IP pinning enabled', async () => {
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

    expect(screen.getByRole('link', {name: 'See the full instructions'})).toHaveAttribute(
      'href',
      'https://sentry.io/agent-handoff.md?preview=1&flow=onboarding'
    );
    expect(screen.getByText(/Read and follow/)).toHaveTextContent(
      'Read and follow https://sentry-jest-tests.example.com/agent-handoff.md verbatim. Your handoff code is sntryh_****.'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Copy agent prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledTimes(1));
    expect(onCopySuccess).toHaveBeenCalledWith(handoffId);
    expect(mint).toHaveBeenCalledWith(
      url,
      expect.objectContaining({
        data: {
          context,
          disableIpPinning: false,
          flow: 'onboarding',
        },
      })
    );
    const item = write.mock.calls[0]![0][0] as {
      data: Record<string, Promise<Blob>>;
    };
    await expect(item.data['text/plain']!.then(blob => blob.text())).resolves.toBe(
      prompt
    );
  });

  it('can disable IP pinning before copying', async () => {
    const mint = MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Advanced options'}));
    await userEvent.click(screen.getByRole('menuitemradio', {name: /Use IP pinning/}));

    expect(
      screen.getByText(/anyone with this prompt can use its handoff code/)
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Copy agent prompt'}));

    await waitFor(() =>
      expect(mint).toHaveBeenCalledWith(
        url,
        expect.objectContaining({
          data: {
            context,
            disableIpPinning: true,
            flow: 'onboarding',
          },
        })
      )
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

  it('shows prompt creation errors', async () => {
    MockApiClient.addMockResponse({
      url,
      method: 'POST',
      statusCode: 503,
      body: {detail: 'Unavailable'},
    });
    render(
      <AgentHandoffPrompt
        context={context}
        feedbackSource={feedbackSource}
        flow={AgentHandoffFlow.ONBOARDING}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Copy agent prompt'}));

    expect(
      await screen.findByText('Unable to create your agent prompt. Try again.')
    ).toBeInTheDocument();
  });

  it('reveals the handoff code in the prompt when the clipboard is blocked', async () => {
    MockApiClient.addMockResponse({
      url,
      method: 'POST',
      body: {code, handoffId, expiresAt: new Date(Date.now() + 300_000).toISOString()},
    });
    write.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: jest.fn(() => false),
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

    await userEvent.click(screen.getByRole('button', {name: 'Copy agent prompt'}));

    expect(
      await screen.findByText(/Unable to copy your agent prompt/)
    ).toBeInTheDocument();
    expect(screen.getByText(code)).toBeInTheDocument();
    expect(screen.queryByText('sntryh_****')).not.toBeInTheDocument();
    expect(onCopySuccess).not.toHaveBeenCalled();
    // Native copy must go through so the user can copy the revealed prompt by hand.
    expect(fireEvent.copy(screen.getByText(code))).toBe(true);

    await userEvent.click(screen.getByRole('button', {name: 'Copy agent prompt'}));

    await waitFor(() => expect(onCopySuccess).toHaveBeenCalledWith(handoffId));
    expect(screen.getByText('sntryh_****')).toBeInTheDocument();
    expect(screen.queryByText(code)).not.toBeInTheDocument();
    expect(
      screen.queryByText(/Unable to copy your agent prompt/)
    ).not.toBeInTheDocument();
    Reflect.deleteProperty(document, 'execCommand');
  });

  it('explains when a selected prompt is copied before its context is ready', async () => {
    render(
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
  });
});
