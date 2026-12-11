import {OrganizationIntegrationsFixture} from 'sentry-fixture/organizationIntegrations';

import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';

import {AwsConnectionSettings} from './awsConnectionSettings';

const organizationSlug = 'org-slug';
const roleArn = 'arn:aws:iam::123456789012:role/sentry-seer/Telemetry';
const newRoleArn = 'arn:aws:iam::123456789012:role/sentry-seer/Replacement';
const region = 'us-east-1';
const endpoint = getApiUrl(
  '/organizations/$organizationIdOrSlug/integrations/$integrationId/',
  {path: {organizationIdOrSlug: organizationSlug, integrationId: '1'}}
);
const verifyUrl = '/organizations/org-slug/monitoring-providers/aws/verify-connection/';

function renderSettings() {
  const integration = OrganizationIntegrationsFixture({
    configData: {role_arn: roleArn, region, connection_status: 'unverified'},
    configOrganization: [
      {
        type: 'select',
        name: 'region',
        label: 'AWS MCP Region',
        choices: [[region, region]],
      },
    ],
  });
  const onUpdated = jest.fn().mockResolvedValue(undefined);
  render(
    <AwsConnectionSettings
      endpoint={endpoint}
      integration={integration}
      organizationSlug={organizationSlug}
      onUpdated={onUpdated}
    />
  );
  return onUpdated;
}

it('saves the new role before verifying it in the cell', async () => {
  const setup = MockApiClient.addMockResponse({url: endpoint, method: 'POST', body: {}});
  const verify = MockApiClient.addMockResponse({
    url: verifyUrl,
    method: 'POST',
    body: {connectionStatus: 'connected'},
  });
  const onUpdated = renderSettings();

  const field = screen.getByRole('textbox', {name: 'IAM Role ARN'});
  await userEvent.clear(field);
  await userEvent.type(field, newRoleArn);
  await userEvent.click(screen.getByRole('button', {name: 'Save and verify'}));

  await waitFor(() => expect(onUpdated).toHaveBeenCalledTimes(1));
  expect(setup).toHaveBeenCalledWith(
    endpoint,
    expect.objectContaining({data: {role_arn: newRoleArn, region}})
  );
  expect(verify).toHaveBeenCalledWith(
    verifyUrl,
    expect.objectContaining({data: {roleArn: newRoleArn, region}})
  );
  expect(setup.mock.invocationCallOrder[0]).toBeLessThan(
    verify.mock.invocationCallOrder[0]!
  );
});

it('retests the current connection without changing the configuration', async () => {
  const setup = MockApiClient.addMockResponse({url: endpoint, method: 'POST', body: {}});
  const verify = MockApiClient.addMockResponse({
    url: verifyUrl,
    method: 'POST',
    statusCode: 502,
  });
  renderSettings();

  await userEvent.click(screen.getByRole('button', {name: 'Verify connection'}));

  expect(
    await screen.findByText('Could not verify the AWS connection. Try again.')
  ).toBeInTheDocument();
  expect(verify).toHaveBeenCalledWith(
    verifyUrl,
    expect.objectContaining({data: {roleArn, region}})
  );
  expect(setup).not.toHaveBeenCalled();
});
