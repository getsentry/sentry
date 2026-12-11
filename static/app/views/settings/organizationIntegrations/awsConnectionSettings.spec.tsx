import {AwsSeerResponses} from 'sentry-fixture/awsSeerResponses';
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

function getProps(configData: Record<string, unknown> = {}) {
  return {
    endpoint,
    organizationSlug,
    onUpdated: jest.fn().mockResolvedValue(undefined),
    integration: OrganizationIntegrationsFixture({
      configData: {
        role_arn: roleArn,
        region,
        connection_status: 'unverified',
        ...configData,
      },
      configOrganization: [
        {
          type: 'select',
          name: 'region',
          label: 'AWS MCP Region',
          choices: [[region, region]],
        },
      ],
    }),
  };
}

it('saves the new role before verifying it in the cell', async () => {
  const setup = MockApiClient.addMockResponse({url: endpoint, method: 'POST', body: {}});
  const verify = MockApiClient.addMockResponse({
    url: verifyUrl,
    method: 'POST',
    body: {connectionStatus: 'connected'},
  });
  const props = getProps();
  render(<AwsConnectionSettings {...props} />);

  const field = screen.getByRole('textbox', {name: 'IAM Role ARN'});
  await userEvent.clear(field);
  await userEvent.type(field, newRoleArn);
  await userEvent.click(screen.getByRole('button', {name: 'Save and verify'}));

  await waitFor(() => expect(props.onUpdated).toHaveBeenCalledTimes(1));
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
    statusCode: 404,
    body: {detail: 'AWS for Seer is not configured.'},
  });
  render(<AwsConnectionSettings {...getProps()} />);

  await userEvent.click(screen.getByRole('button', {name: 'Verify connection'}));

  expect(await screen.findByText('AWS for Seer is not configured.')).toBeInTheDocument();
  expect(verify).toHaveBeenCalledWith(
    verifyUrl,
    expect.objectContaining({data: {roleArn, region}})
  );
  expect(setup).not.toHaveBeenCalled();
});

it('shows save errors on the field without verifying, and clears them on retry', async () => {
  MockApiClient.addMockResponse({
    url: endpoint,
    method: 'POST',
    statusCode: 400,
    body: {roleArn: ['This role is not allowed.']},
  });
  const verify = MockApiClient.addMockResponse({
    url: verifyUrl,
    method: 'POST',
    body: {connectionStatus: 'connected'},
  });
  render(<AwsConnectionSettings {...getProps()} />);

  const field = screen.getByRole('textbox', {name: 'IAM Role ARN'});
  await userEvent.type(field, 'x');
  await userEvent.click(screen.getByRole('button', {name: 'Save and verify'}));

  expect(await screen.findByText('This role is not allowed.')).toBeInTheDocument();
  expect(
    screen.getByText('Could not save the AWS connection settings.')
  ).toBeInTheDocument();
  expect(verify).not.toHaveBeenCalled();

  await userEvent.type(field, '{Backspace}');
  await userEvent.click(screen.getByRole('button', {name: 'Verify connection'}));

  await waitFor(() => expect(verify).toHaveBeenCalled());
  expect(
    screen.queryByText('Could not save the AWS connection settings.')
  ).not.toBeInTheDocument();
});

it.each([
  ['connected', 'Connected', null],
  ['error', 'Verification failed', 'Require the external ID.'],
])('shows the stored %s verification result', (status, label, errorDetail) => {
  render(
    <AwsConnectionSettings
      {...getProps({connection_status: status, error_detail: errorDetail})}
    />
  );

  expect(screen.getByRole('status')).toHaveTextContent(label);
  expect(screen.queryAllByText('Require the external ID.')).toHaveLength(
    errorDetail ? 1 : 0
  );
});

it('renders the configuration the backend serves for an installed integration', () => {
  const {configData, configOrganization} = AwsSeerResponses.settings_get.body;
  render(
    <AwsConnectionSettings
      {...getProps()}
      integration={OrganizationIntegrationsFixture({configData, configOrganization})}
    />
  );

  expect(screen.getByRole('status')).toHaveTextContent('Connected');
  expect(screen.getByRole('textbox', {name: 'IAM Role ARN'})).toHaveValue(
    configData.role_arn
  );
  expect(screen.getByText(configData.external_id)).toBeInTheDocument();
  expect(screen.getByRole('button', {name: 'Verify connection'})).toBeInTheDocument();
});
