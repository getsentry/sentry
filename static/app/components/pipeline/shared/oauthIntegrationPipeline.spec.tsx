import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {linearIntegrationPipeline} from 'sentry/components/pipeline/integrationLinear';
import {supabaseIntegrationPipeline} from 'sentry/components/pipeline/integrationSupabase';
import {openPipelineModal} from 'sentry/components/pipeline/modal';
import {
  createMakeStepProps,
  dispatchPipelineMessage,
  setupMockPopup,
} from 'sentry/components/pipeline/testUtils';

const organization = OrganizationFixture();
const API_URL = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
const makeStepProps = createMakeStepProps({totalSteps: 1});

describe.each([
  {
    pipeline: linearIntegrationPipeline,
    name: 'Linear',
    oauthUrl: 'https://linear.app/oauth/authorize?client_id=sentry-app-id&actor=app',
  },
  {
    pipeline: supabaseIntegrationPipeline,
    name: 'Supabase',
    oauthUrl: 'https://api.supabase.com/v1/oauth/authorize?client_id=sentry-app-id',
  },
])('$name integration pipeline', ({pipeline, name, oauthUrl}) => {
  const {provider} = pipeline;
  const description = `Connect your ${name} account so Seer can read it.`;
  const canceledMessage = `${name} authorization was canceled. Try again.`;
  const stepData = {oauthUrl, description, canceledMessage};
  const LoginStep = pipeline.steps[0].component;
  const authorizeButton = {name: `Authorize ${name}`};
  const integration = OrganizationIntegrationsFixture({
    name: `${name} (Example)`,
    provider: {
      key: provider,
      slug: provider,
      name,
      canAdd: true,
      canDisable: false,
      features: ['seer-context'],
      aspects: {},
    },
    configData: {},
  });
  let mockPopup: Window;

  function mockInitialization() {
    return MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({action: 'initialize', provider})],
      body: {step: 'oauth_login', stepIndex: 0, totalSteps: 1, provider, data: stepData},
    });
  }

  function sendCallback(data: Record<string, string>) {
    dispatchPipelineMessage({
      source: mockPopup,
      data: {_pipeline_source: 'sentry-pipeline', state: 'pipeline-state', ...data},
    });
  }

  beforeEach(() => {
    mockPopup = setupMockPopup();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('installs through the registered pipeline using an authorization code', async () => {
    mockInitialization();
    const onComplete = jest.fn();
    const install = MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({code: 'auth-code', state: 'pipeline-state'})],
      body: {status: 'complete', data: integration},
    });
    renderGlobalModal({organization});

    act(() => openPipelineModal({type: 'integration', provider, onComplete}));
    await userEvent.click(await screen.findByRole('button', authorizeButton));
    expect(screen.getByText(description)).toBeInTheDocument();
    expect(window.open).toHaveBeenCalledWith(
      oauthUrl,
      'pipeline_popup',
      expect.any(String)
    );
    sendCallback({code: 'auth-code'});

    await waitFor(() => expect(onComplete).toHaveBeenCalledWith(integration));
    expect(install).toHaveBeenCalledWith(
      API_URL,
      expect.objectContaining({data: {code: 'auth-code', state: 'pipeline-state'}})
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('shows connection errors and allows another authorization attempt', async () => {
    const initialize = mockInitialization();
    const onComplete = jest.fn();
    const message = `${name} authorization failed. Connect again.`;
    MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({code: 'expired-code', state: 'pipeline-state'})],
      statusCode: 400,
      body: {status: 'error', data: {detail: message}},
    });
    MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({code: 'new-code', state: 'pipeline-state'})],
      body: {status: 'complete', data: integration},
    });
    renderGlobalModal({organization});

    act(() => openPipelineModal({type: 'integration', provider, onComplete}));
    await userEvent.click(await screen.findByRole('button', authorizeButton));
    sendCallback({code: 'expired-code'});

    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(onComplete).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', authorizeButton));
    sendCallback({code: 'new-code'});

    await waitFor(() => expect(onComplete).toHaveBeenCalledWith(integration));
    expect(initialize).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('allows retrying canceled authorization without submitting an empty code', async () => {
    const advance = jest.fn();
    render(<LoginStep {...makeStepProps({stepData, advance})} />);
    await userEvent.click(screen.getByRole('button', authorizeButton));
    sendCallback({error: 'access_denied'});

    expect(screen.getByRole('alert')).toHaveTextContent(canceledMessage);
    expect(advance).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', authorizeButton));
    sendCallback({code: 'auth-code'});

    expect(advance).toHaveBeenCalledWith({code: 'auth-code', state: 'pipeline-state'});
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('disables authorization without generic copy until the backend responds', () => {
    render(<LoginStep {...makeStepProps({stepData: {}})} />);
    expect(screen.getByRole('button', authorizeButton)).toBeDisabled();
    expect(screen.queryByText(/Authorize your .* account/)).not.toBeInTheDocument();
  });

  it('falls back to generic copy when the backend sends none', async () => {
    render(<LoginStep {...makeStepProps({stepData: {oauthUrl}})} />);
    expect(
      screen.getByText(
        `Authorize your ${name} account with Sentry to complete the integration setup.`
      )
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', authorizeButton));
    sendCallback({error: 'access_denied'});

    expect(screen.getByRole('alert')).toHaveTextContent(
      `${name} authorization was canceled.`
    );
  });

  it('prevents opening another popup while the callback is being submitted', async () => {
    render(<LoginStep {...makeStepProps({stepData, isAdvancing: true})} />);
    const button = screen.getByRole('button', authorizeButton);
    expect(button).toHaveAttribute('aria-busy', 'true');
    await userEvent.click(button);
    expect(window.open).not.toHaveBeenCalled();
  });
});
