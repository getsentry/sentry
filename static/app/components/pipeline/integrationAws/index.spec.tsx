import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';

import {getPipelineDefinition} from 'sentry/components/pipeline/registry';
import {createMakeStepProps} from 'sentry/components/pipeline/testUtils';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {awsIntegrationPipeline} from '.';

const AwsRoleStep = awsIntegrationPipeline.steps[0].component;
const AwsVerificationStep = awsIntegrationPipeline.steps[1].component;
const makeStepProps = createMakeStepProps({totalSteps: 2});
const roleArn = 'arn:aws:iam::123456789012:role/sentry-seer/SeerTelemetry';
const VERIFY_URL = '/organizations/org-slug/monitoring-providers/aws/verify-connection/';
const stepData = {
  cloudFormationTemplate: {AWSTemplateFormatVersion: '2010-09-09'},
  externalId: '11111111-1111-4111-8111-111111111111',
  principalArn: 'arn:aws:iam::987654321098:role/SeerWorkload',
  regions: ['us-east-1', 'eu-west-1'],
};

it('is the pipeline that starts AWS for Seer setup', () => {
  expect(getPipelineDefinition('integration', 'aws')).toBe(awsIntegrationPipeline);
});

describe('AWS role setup', () => {
  it('shows the organization trust configuration and CloudFormation setup', () => {
    render(<AwsRoleStep {...makeStepProps({stepData})} />);

    expect(screen.getByRole('textbox', {name: 'External ID'})).toHaveValue(
      stepData.externalId
    );
    expect(screen.getByRole('textbox', {name: 'External ID'})).toHaveAttribute(
      'readonly'
    );
    expect(screen.getByRole('textbox', {name: 'Sentry Workload Role'})).toHaveValue(
      stepData.principalArn
    );
    expect(screen.getByRole('button', {name: 'Download template'})).toBeEnabled();
    expect(screen.getByRole('button', {name: 'Open CloudFormation'})).toHaveAttribute(
      'href',
      'https://console.aws.amazon.com/cloudformation/home#/stacks/create/template'
    );
    expect(
      screen.getByText(/You need permission to create IAM roles in that account/)
    ).toBeInTheDocument();
  });

  it('advances to verification with only the role and region', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await userEvent.type(screen.getByRole('textbox', {name: 'IAM Role ARN'}), roleArn);
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() =>
      expect(advance).toHaveBeenCalledWith({roleArn, region: 'us-east-1'})
    );
  });

  it('rejects non-role identities before submitting', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await userEvent.type(
      screen.getByRole('textbox', {name: 'IAM Role ARN'}),
      'arn:aws:iam::123456789012:root'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(advance).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox', {name: 'IAM Role ARN'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });

  it('waits for the server-generated configuration', () => {
    render(<AwsRoleStep {...makeStepProps({stepData: null, isInitializing: true})} />);
    expect(screen.getByRole('button', {name: 'Continue'})).toBeDisabled();
    expect(screen.getByRole('button', {name: 'Download template'})).toBeDisabled();
  });
});

describe('AWS connection verification', () => {
  const verificationInput = {roleArn, region: 'eu-west-1'};

  it('submits only the server-issued receipt after verification succeeds', async () => {
    const verify = MockApiClient.addMockResponse({
      url: VERIFY_URL,
      method: 'POST',
      body: {connectionStatus: 'connected', verificationReceipt: 'signed-receipt'},
    });
    const advance = jest.fn();
    render(
      <AwsVerificationStep {...makeStepProps({stepData: verificationInput, advance})} />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Verify and connect'}));

    expect(verify).toHaveBeenCalledWith(
      VERIFY_URL,
      expect.objectContaining({data: verificationInput})
    );
    await waitFor(() =>
      expect(advance).toHaveBeenCalledWith({verificationReceipt: 'signed-receipt'})
    );
  });

  it('shows an IAM error without advancing and allows another check', async () => {
    MockApiClient.addMockResponse({
      url: VERIFY_URL,
      method: 'POST',
      body: {
        connectionStatus: 'error',
        verificationReceipt: 'failure-receipt',
        errorDetail: 'Require the external ID.',
      },
    });
    const advance = jest.fn();
    render(
      <AwsVerificationStep {...makeStepProps({stepData: verificationInput, advance})} />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Verify and connect'}));

    expect(await screen.findByText('Require the external ID.')).toBeInTheDocument();
    expect(advance).not.toHaveBeenCalled();
    expect(screen.getByRole('button', {name: 'Verify and connect'})).toBeEnabled();
  });

  it('leaves pipeline step errors to the setup dialog', () => {
    const advanceError = new RequestError('POST', '/', new Error('Request failed'));
    advanceError.status = 400;
    advanceError.responseJSON = {
      status: 'error',
      data: {detail: 'Please verify the configured AWS role again.'},
    };
    render(
      <AwsVerificationStep
        {...makeStepProps({stepData: verificationInput, advanceError})}
      />
    );

    expect(
      screen.queryByText('Something went wrong. Please try again.')
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText('Please verify the configured AWS role again.')
    ).not.toBeInTheDocument();
  });

  it('shows why the latest check failed, over an earlier setup error', async () => {
    MockApiClient.addMockResponse({
      url: VERIFY_URL,
      method: 'POST',
      statusCode: 404,
      body: {detail: 'AWS for Seer is not configured.'},
    });
    const advanceError = new RequestError('POST', '/', new Error('Request failed'));
    advanceError.responseJSON = {detail: 'Verify the AWS role again.'};
    render(
      <AwsVerificationStep
        {...makeStepProps({stepData: verificationInput, advanceError})}
      />
    );
    expect(screen.getByText('Verify the AWS role again.')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Verify and connect'}));

    expect(
      await screen.findByText('AWS for Seer is not configured.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Verify the AWS role again.')).not.toBeInTheDocument();
  });
});
