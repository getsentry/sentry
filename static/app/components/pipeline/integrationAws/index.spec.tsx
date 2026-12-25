import {render, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {getPipelineDefinition} from 'sentry/components/pipeline/registry';
import {createMakeStepProps} from 'sentry/components/pipeline/testUtils';
import {RequestError} from 'sentry/utils/requestError/requestError';

import {awsIntegrationPipeline} from '.';

const AwsRoleStep = awsIntegrationPipeline.steps[0].component;
const AwsVerificationStep = awsIntegrationPipeline.steps[1].component;
const makeStepProps = createMakeStepProps({totalSteps: 2});
const roleArn = 'arn:aws:iam::123456789012:role/sentry-seer/sentry-org-1';
const VERIFY_URL = '/organizations/org-slug/monitoring-providers/aws/verify-connection/';
const quickCreateUrl = (region: string) =>
  `https://${region}.console.aws.amazon.com/cloudformation/home?region=${region}#/stacks/create/review?stackName=Sentry-Seer-sentry-org-1`;
const stepData = {
  cloudFormationTemplate: {AWSTemplateFormatVersion: '2010-09-09'},
  externalId: 'sentry-org-1',
  principalArn: 'arn:aws:iam::943013980633:role/seer-aws-mcp-us',
  regions: ['us-east-1', 'eu-west-1'],
  roleName: 'sentry-org-1',
  rolePath: '/sentry-seer/',
  quickCreateUrls: {
    'us-east-1': quickCreateUrl('us-east-1'),
    'eu-west-1': quickCreateUrl('eu-west-1'),
  },
};
const stepDataWithoutQuickCreate = {...stepData, quickCreateUrls: {}};

it('is the pipeline that starts AWS for Seer setup', () => {
  expect(getPipelineDefinition('integration', 'aws')).toBe(awsIntegrationPipeline);
});

describe('AWS role setup', () => {
  it('shows the organization trust configuration and the role the stack creates', () => {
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
    expect(screen.getByText('/sentry-seer/sentry-org-1')).toBeInTheDocument();
    expect(
      screen.getByText(
        /You need permission to create CloudFormation stacks and IAM roles/
      )
    ).toBeInTheDocument();
  });

  it('launches the stack in the selected region', async () => {
    render(<AwsRoleStep {...makeStepProps({stepData})} />);

    expect(screen.getByRole('button', {name: 'Launch stack in AWS'})).toHaveAttribute(
      'href',
      quickCreateUrl('us-east-1')
    );
    expect(screen.getByText(/Tick the box acknowledging/)).toBeInTheDocument();
    expect(
      screen.getByText(/If you download the template instead, uploading it also needs/)
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', {name: 'Download template instead'})
    ).toBeInTheDocument();

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'AWS MCP Region'}),
      'eu-west-1'
    );

    expect(screen.getByRole('button', {name: 'Launch stack in AWS'})).toHaveAttribute(
      'href',
      quickCreateUrl('eu-west-1')
    );
  });

  it('offers the template download when there is no stack link', async () => {
    render(<AwsRoleStep {...makeStepProps({stepData: stepDataWithoutQuickCreate})} />);

    expect(
      screen.queryByRole('button', {name: 'Launch stack in AWS'})
    ).not.toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Download template'})).toBeEnabled();
    expect(screen.getByText(/Its parameters are pre-filled/)).toBeInTheDocument();
    expect(
      screen.getByText(/Uploading the template file also needs permission to create S3/)
    ).toBeInTheDocument();

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'AWS MCP Region'}),
      'eu-west-1'
    );

    expect(screen.getByRole('button', {name: 'Open CloudFormation'})).toHaveAttribute(
      'href',
      'https://eu-west-1.console.aws.amazon.com/cloudformation/home?region=eu-west-1#/stacks/create/template'
    );
  });

  it('advances with the account ID and region', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'AWS MCP Region'}),
      'eu-west-1'
    );
    // The AWS console shows account IDs with dashes.
    await userEvent.type(
      screen.getByRole('textbox', {name: 'AWS Account ID'}),
      '1234-5678-9012'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() =>
      expect(advance).toHaveBeenCalledWith({
        accountId: '123456789012',
        region: 'eu-west-1',
      })
    );
  });

  it('takes the account ID from the RoleArn the stack outputs', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await userEvent.click(screen.getByRole('textbox', {name: 'AWS Account ID'}));
    await userEvent.paste(roleArn);
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() =>
      expect(advance).toHaveBeenCalledWith({
        accountId: '123456789012',
        region: 'us-east-1',
      })
    );
  });

  it('rejects Sentry’s workload role ARN in place of the account ID', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await userEvent.click(screen.getByRole('textbox', {name: 'AWS Account ID'}));
    await userEvent.paste(stepData.principalArn);
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(advance).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox', {name: 'AWS Account ID'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });

  it('rejects an account ID that is not 12 digits before submitting', async () => {
    const advance = jest.fn();
    render(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    await userEvent.type(
      screen.getByRole('textbox', {name: 'AWS Account ID'}),
      'arn:aws:iam::123456789012:root'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    expect(advance).not.toHaveBeenCalled();
    expect(screen.getByRole('textbox', {name: 'AWS Account ID'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });

  it('waits for the server-generated configuration', () => {
    render(<AwsRoleStep {...makeStepProps({stepData: null, isInitializing: true})} />);
    expect(screen.getByRole('button', {name: 'Continue'})).toBeDisabled();
    expect(screen.getByRole('button', {name: 'Download template'})).toBeDisabled();
  });

  it('selects the first region once the configuration arrives', async () => {
    const {rerender} = render(
      <AwsRoleStep {...makeStepProps({stepData: null, isInitializing: true})} />
    );

    rerender(<AwsRoleStep {...makeStepProps({stepData})} />);

    expect(
      await screen.findByRole('button', {name: 'Launch stack in AWS'})
    ).toHaveAttribute('href', quickCreateUrl('us-east-1'));
  });

  it('selects the first region even if the account ID is entered during initialization', async () => {
    const advance = jest.fn();
    const {rerender} = render(
      <AwsRoleStep {...makeStepProps({stepData: null, isInitializing: true})} />
    );

    // The user enters their account ID before the configuration arrives.
    await userEvent.type(
      screen.getByRole('textbox', {name: 'AWS Account ID'}),
      '123456789012'
    );

    rerender(<AwsRoleStep {...makeStepProps({stepData, advance})} />);

    expect(screen.getByRole('textbox', {name: 'AWS Account ID'})).toHaveValue(
      '123456789012'
    );
    expect(
      await screen.findByRole('button', {name: 'Launch stack in AWS'})
    ).toHaveAttribute('href', quickCreateUrl('us-east-1'));

    await userEvent.click(screen.getByRole('button', {name: 'Continue'}));

    await waitFor(() =>
      expect(advance).toHaveBeenCalledWith({
        accountId: '123456789012',
        region: 'us-east-1',
      })
    );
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
