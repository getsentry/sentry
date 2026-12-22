import {OrganizationFixture} from 'sentry-fixture/organization';
import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {
  act,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {openPipelineModal} from 'sentry/components/pipeline/modal';

it('keeps the form on failed discovery and reports the verified tool count on retry', async () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
  const init = MockApiClient.addMockResponse({
    url,
    method: 'POST',
    match: [MockApiClient.matchData({action: 'initialize', provider: 'custom-mcp'})],
    body: {
      step: 'custom_mcp_credentials',
      stepIndex: 0,
      totalSteps: 1,
      provider: 'custom-mcp',
      data: {},
    },
  });
  const endpoint = 'https://docs.example.org/mcp';
  MockApiClient.addMockResponse({
    url,
    method: 'POST',
    match: [MockApiClient.matchData({url: endpoint, auth: 'auto', name: 'Docs'})],
    statusCode: 400,
    body: {status: 'error', data: {detail: 'Check authentication.'}},
  });
  MockApiClient.addMockResponse({
    url,
    method: 'POST',
    match: [MockApiClient.matchData({url: endpoint, auth: 'bearer', token: 'new-token'})],
    body: {
      status: 'complete',
      data: {...OrganizationIntegrationsFixture(), configData: {toolCount: 3}},
    },
  });
  const onComplete = jest.fn();
  renderGlobalModal({organization});
  act(() => openPipelineModal({type: 'integration', provider: 'custom-mcp', onComplete}));
  await userEvent.type(await screen.findByRole('textbox', {name: 'Name'}), 'Docs');
  await userEvent.type(screen.getByRole('textbox', {name: 'Server URL'}), endpoint);
  await userEvent.click(screen.getByRole('button', {name: 'Save and test'}));
  expect(await screen.findByText('Check authentication.')).toBeInTheDocument();
  expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue('Docs');
  await userEvent.click(screen.getByText('Automatic'));
  await userEvent.click(await screen.findByText('Bearer token'));
  await userEvent.type(screen.getByLabelText('Bearer token'), 'new-token');
  await userEvent.click(screen.getByRole('button', {name: 'Save and test'}));
  expect(await screen.findByText('Connected. Found 3 tools.')).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', {name: 'Done'}));
  await waitFor(() => expect(onComplete).toHaveBeenCalledTimes(1));
  expect(init).toHaveBeenCalledTimes(1);
});

it('lets an admin reconnect a disabled installation without resubmitting its ID or secrets', async () => {
  const organization = OrganizationFixture();
  const url = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
  const endpoint = 'https://docs.example.org/mcp';
  const initialData = {integrationId: '42'};
  MockApiClient.addMockResponse({
    url,
    method: 'POST',
    match: [
      MockApiClient.matchData({
        action: 'initialize',
        provider: 'custom-mcp',
        initialData,
      }),
    ],
    body: {
      step: 'custom_mcp_credentials',
      stepIndex: 0,
      totalSteps: 1,
      provider: 'custom-mcp',
      data: {
        initial: {
          ...initialData,
          name: 'Docs',
          url: endpoint,
          auth: 'oauth',
          needsReauth: true,
          headerKeys: ['X-Region'],
        },
      },
    },
  });
  const reconnect = MockApiClient.addMockResponse({
    url,
    method: 'POST',
    match: [MockApiClient.matchData({url: endpoint, auth: 'oauth', reconnect: true})],
    body: {
      status: 'complete',
      data: {...OrganizationIntegrationsFixture(), configData: {toolCount: 3}},
    },
  });
  renderGlobalModal({organization});
  act(() =>
    openPipelineModal({
      type: 'integration',
      provider: 'custom-mcp',
      initialData,
      onComplete: jest.fn(),
    })
  );
  expect(
    await screen.findByText(
      'Authorization failed. Reconnect this server to use its tools again.'
    )
  ).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', {name: 'Reconnect'}));
  expect(await screen.findByText('Connected. Found 3 tools.')).toBeInTheDocument();
  const submitted = reconnect.mock.calls[0]![1].data;
  expect(submitted).not.toHaveProperty('integrationId');
  expect(submitted).not.toHaveProperty('needsReauth');
  expect(submitted).toMatchObject({
    clientSecret: '',
    token: '',
    headers: [{key: 'X-Region', value: ''}],
  });
});
