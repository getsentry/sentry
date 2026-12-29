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
import {planetScaleIntegrationPipeline} from 'sentry/components/pipeline/integrationPlanetScale';
import {supabaseIntegrationPipeline} from 'sentry/components/pipeline/integrationSupabase';
import {vercelSeerIntegrationPipeline} from 'sentry/components/pipeline/integrationVercelSeer';
import {openPipelineModal} from 'sentry/components/pipeline/modal';
import {
  createMakeStepProps,
  dispatchPipelineMessage,
  setupMockPopup,
} from 'sentry/components/pipeline/testUtils';

const organization = OrganizationFixture();
const API_URL = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
const makeStepProps = createMakeStepProps({totalSteps: 1});
const serviceAccountCheckbox = {name: /authorize with a PlanetScale service account/};

async function noAcknowledgement() {}

async function acknowledgeServiceAccount() {
  await userEvent.click(screen.getByRole('checkbox', serviceAccountCheckbox));
}

async function acknowledgeDedicatedUser() {
  await userEvent.click(
    screen.getByRole('checkbox', {name: /a Vercel user created for this connection/})
  );
}

describe.each([
  {
    pipeline: linearIntegrationPipeline,
    name: 'Linear',
    oauthUrl: 'https://linear.app/oauth/authorize?client_id=sentry-app-id&actor=app',
    description: /which a Linear workspace admin must approve/,
    canceledMessage:
      'Linear authorization was canceled. Authorize your workspace to try again.',
    acknowledge: noAcknowledgement,
  },
  {
    pipeline: supabaseIntegrationPipeline,
    name: 'Supabase',
    oauthUrl: 'https://api.supabase.com/v1/oauth/authorize?client_id=sentry-app-id',
    description: /which a Supabase organization owner must authorize/,
    canceledMessage:
      'Supabase authorization was canceled. Authorize your organization to try again.',
    acknowledge: noAcknowledgement,
  },
  {
    pipeline: planetScaleIntegrationPipeline,
    name: 'PlanetScale',
    oauthUrl: 'https://app.planetscale.com/oauth/authorize?client_id=sentry-app-id',
    description: /Select one organization when PlanetScale asks/,
    canceledMessage:
      'PlanetScale authorization was canceled. Authorize your organization to try again.',
    acknowledge: acknowledgeServiceAccount,
  },
  {
    pipeline: vercelSeerIntegrationPipeline,
    name: 'Vercel',
    oauthUrl: 'https://vercel.com/oauth/authorize?client_id=sentry-app-id',
    description: /Select one team when Vercel asks/,
    canceledMessage:
      'Vercel authorization was canceled. Authorize your team to try again.',
    acknowledge: acknowledgeDedicatedUser,
  },
])(
  '$name integration pipeline',
  ({pipeline, name, oauthUrl, description, canceledMessage, acknowledge}) => {
    const {provider} = pipeline;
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
        body: {
          step: 'oauth_login',
          stepIndex: 0,
          totalSteps: 1,
          provider,
          data: {oauthUrl},
        },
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
      const button = await screen.findByRole('button', authorizeButton);
      await acknowledge();
      await userEvent.click(button);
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
      const button = await screen.findByRole('button', authorizeButton);
      await acknowledge();
      await userEvent.click(button);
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
      render(<LoginStep {...makeStepProps({stepData: {oauthUrl}, advance})} />);
      await acknowledge();
      await userEvent.click(screen.getByRole('button', authorizeButton));
      sendCallback({error: 'access_denied'});

      expect(screen.getByRole('alert')).toHaveTextContent(canceledMessage);
      expect(advance).not.toHaveBeenCalled();
      await userEvent.click(screen.getByRole('button', authorizeButton));
      sendCallback({code: 'auth-code'});

      expect(advance).toHaveBeenCalledWith({code: 'auth-code', state: 'pipeline-state'});
      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });

    it('disables authorization until the URL is ready', () => {
      render(<LoginStep {...makeStepProps({stepData: {}})} />);
      expect(screen.getByRole('button', authorizeButton)).toBeDisabled();
    });

    it('prevents opening another popup while the callback is being submitted', async () => {
      render(<LoginStep {...makeStepProps({stepData: {oauthUrl}, isAdvancing: true})} />);
      await acknowledge();
      const button = screen.getByRole('button', authorizeButton);
      expect(button).toHaveAttribute('aria-busy', 'true');
      await userEvent.click(button);
      expect(window.open).not.toHaveBeenCalled();
    });
  }
);

describe('PlanetScale service account acknowledgement', () => {
  const LoginStep = planetScaleIntegrationPipeline.steps[0].component;
  const oauthUrl = 'https://app.planetscale.com/oauth/authorize?client_id=sentry-app-id';
  const authorizeButton = {name: 'Authorize PlanetScale'};

  beforeEach(() => {
    setupMockPopup();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('requires the acknowledgement before authorizing', async () => {
    render(<LoginStep {...makeStepProps({stepData: {oauthUrl}})} />);
    const checkbox = screen.getByRole('checkbox', serviceAccountCheckbox);
    expect(checkbox).not.toBeChecked();
    expect(checkbox).toBeRequired();
    expect(screen.getByRole('button', authorizeButton)).toBeDisabled();

    await userEvent.click(checkbox);
    expect(screen.getByRole('button', authorizeButton)).toBeEnabled();

    await userEvent.click(checkbox);
    expect(screen.getByRole('button', authorizeButton)).toBeDisabled();
    expect(window.open).not.toHaveBeenCalled();
  });

  it('disables reopening the popup after the acknowledgement is unchecked', async () => {
    render(<LoginStep {...makeStepProps({stepData: {oauthUrl}})} />);
    await acknowledgeServiceAccount();
    await userEvent.click(screen.getByRole('button', authorizeButton));
    expect(window.open).toHaveBeenCalledTimes(1);

    const reopenButton = screen.getByRole('button', {
      name: 'Reopen authorization window',
    });
    expect(reopenButton).toBeEnabled();

    await userEvent.click(screen.getByRole('checkbox', serviceAccountCheckbox));
    expect(reopenButton).toBeDisabled();
    await userEvent.click(reopenButton);
    expect(window.open).toHaveBeenCalledTimes(1);
  });

  it('keeps authorization disabled until the URL is ready, even when acknowledged', async () => {
    render(<LoginStep {...makeStepProps({stepData: {}})} />);
    await acknowledgeServiceAccount();
    expect(screen.getByRole('button', authorizeButton)).toBeDisabled();
  });
});
