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

import {openPipelineModal} from 'sentry/components/pipeline/modal';
import {createMakeStepProps} from 'sentry/components/pipeline/testUtils';

import {cloudflareIntegrationPipeline} from '.';

const organization = OrganizationFixture();
const API_URL = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
const ACCOUNT_ID = '0123456789abcdef0123456789abcdef';
const CloudflareCredentialsStep = cloudflareIntegrationPipeline.steps[0].component;
const makeStepProps = createMakeStepProps({totalSteps: 1});

function mockInitialization() {
  return MockApiClient.addMockResponse({
    url: API_URL,
    method: 'POST',
    match: [MockApiClient.matchData({action: 'initialize', provider: 'cloudflare'})],
    body: {
      step: 'cloudflare_credentials',
      stepIndex: 0,
      totalSteps: 1,
      provider: 'cloudflare',
      data: {},
    },
  });
}

describe('Cloudflare integration pipeline', () => {
  it('installs through the registered pipeline with trimmed credentials', async () => {
    mockInitialization();
    const integration = OrganizationIntegrationsFixture();
    const onComplete = jest.fn();
    MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({accountId: ACCOUNT_ID, token: 'cfat_token'})],
      body: {status: 'complete', data: integration},
    });
    renderGlobalModal({organization});

    act(() =>
      openPipelineModal({type: 'integration', provider: 'cloudflare', onComplete})
    );

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Account ID'}),
      `  ${ACCOUNT_ID}  `
    );
    const token = screen.getByLabelText('Account API token');
    expect(token).toHaveAttribute('type', 'password');
    await userEvent.type(token, '  cfat_token  ');
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onComplete).toHaveBeenCalledWith(integration));
  });

  it('shows connection errors and retries without restarting the pipeline', async () => {
    const initialize = mockInitialization();
    const onComplete = jest.fn();
    const message = "The token can't list Workers.";
    MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({accountId: ACCOUNT_ID, token: 'cfat_bad'})],
      statusCode: 400,
      body: {status: 'error', data: {detail: message}},
    });
    MockApiClient.addMockResponse({
      url: API_URL,
      method: 'POST',
      match: [MockApiClient.matchData({accountId: ACCOUNT_ID, token: 'cfat_corrected'})],
      body: {status: 'complete', data: OrganizationIntegrationsFixture()},
    });
    renderGlobalModal({organization});

    act(() =>
      openPipelineModal({type: 'integration', provider: 'cloudflare', onComplete})
    );

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Account ID'}),
      ACCOUNT_ID
    );
    const token = screen.getByLabelText('Account API token');
    await userEvent.type(token, 'cfat_bad');
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByRole('alert')).toHaveTextContent(message);
    expect(screen.getByRole('textbox', {name: 'Account ID'})).toHaveValue(ACCOUNT_ID);
    await userEvent.clear(token);
    await userEvent.type(token, 'cfat_corrected');
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));
    expect(initialize).toHaveBeenCalledTimes(1);
  });

  it.each([
    {accountId: '', token: 'cfat_token', error: /Account ID must be 32 characters/},
    {accountId: 'my-account', token: 'cfat_token', error: /Account ID must be 32/},
    {accountId: ACCOUNT_ID, token: '', error: 'Account API token is required'},
  ])('requires both credentials: %j', async ({accountId, token, error}) => {
    const advance = jest.fn();
    render(<CloudflareCredentialsStep {...makeStepProps({stepData: {}, advance})} />);

    await userEvent.click(screen.getByRole('textbox', {name: 'Account ID'}));
    await userEvent.paste(accountId);
    await userEvent.click(screen.getByLabelText('Account API token'));
    await userEvent.paste(token);
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(await screen.findByText(error)).toBeInTheDocument();
    expect(advance).not.toHaveBeenCalled();
  });

  it('explains the permission and that uninstalling keeps the token valid', () => {
    render(<CloudflareCredentialsStep {...makeStepProps({stepData: {}})} />);

    expect(
      screen.getByRole('link', {name: 'Create an account API token'})
    ).toHaveAttribute('href', 'https://dash.cloudflare.com/?to=/:account/api-tokens');
    expect(screen.getByText('Workers Metadata Read-Only')).toBeInTheDocument();
    expect(screen.getByText(/doesn’t revoke the token/)).toBeInTheDocument();
  });
});
