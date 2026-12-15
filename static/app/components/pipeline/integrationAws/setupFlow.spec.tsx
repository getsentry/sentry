import {AwsSeerResponses} from 'sentry-fixture/awsSeerResponses';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import {openPipelineModal} from 'sentry/components/pipeline/modal';

// These run the real setup dialog against responses recorded from the backend, which
// the step-level specs cannot do: they never see how the dialog finds a step or reads
// an error.
const organization = OrganizationFixture();
const PIPELINE = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
const VERIFY = `/organizations/${organization.slug}/monitoring-providers/aws/verify-connection/`;
const {init, step1_ok, bad_arn, verify_ok} = AwsSeerResponses;
const {roleArn} = step1_ok.request;

function mockRecorded(
  url: string,
  recording: {body: unknown; status: number; request?: Record<string, unknown>}
) {
  return MockApiClient.addMockResponse({
    url,
    method: 'POST',
    statusCode: recording.status,
    body: recording.body,
    match: recording.request ? [MockApiClient.matchData(recording.request)] : [],
  });
}

async function openDialog() {
  renderGlobalModal({organization});
  const onComplete = jest.fn();
  act(() => openPipelineModal({type: 'integration', provider: 'aws', onComplete}));
  await screen.findByRole('button', {name: 'Download template'});
  return onComplete;
}

async function submitRole() {
  await userEvent.type(screen.getByRole('textbox', {name: 'IAM Role ARN'}), roleArn);
  await userEvent.click(screen.getByRole('button', {name: 'Continue'}));
}

async function openAndSubmitRole() {
  const onComplete = await openDialog();
  await submitRole();
  return onComplete;
}

describe('AWS setup against recorded backend responses', () => {
  beforeEach(() => {
    mockRecorded(PIPELINE, init);
  });

  it('shows the organization trust values and completes setup', async () => {
    mockRecorded(PIPELINE, step1_ok);
    mockRecorded(VERIFY, verify_ok);
    mockRecorded(PIPELINE, AwsSeerResponses.complete);

    const onComplete = await openDialog();

    expect(screen.getByRole('textbox', {name: 'External ID'})).toHaveValue(
      init.body.data.externalId
    );
    expect(screen.getByRole('textbox', {name: 'Sentry Workload Role'})).toHaveValue(
      init.body.data.principalArn
    );
    await submitRole();
    await userEvent.click(
      await screen.findByRole('button', {name: 'Verify and connect'})
    );
    await waitFor(() => expect(onComplete).toHaveBeenCalled());
    expect(onComplete).toHaveBeenCalledWith(
      expect.objectContaining({id: '7', provider: expect.objectContaining({key: 'aws'})})
    );
  });

  it.each(['wrong_role_receipt', 'principal_changed'] as const)(
    'shows the rejected-step error %s once, without a generic one',
    async name => {
      mockRecorded(PIPELINE, step1_ok);
      mockRecorded(VERIFY, verify_ok);
      mockRecorded(PIPELINE, AwsSeerResponses[name]);

      await openAndSubmitRole();
      await userEvent.click(
        await screen.findByRole('button', {name: 'Verify and connect'})
      );

      expect(
        await screen.findAllByText(AwsSeerResponses[name].body.data.detail)
      ).toHaveLength(1);
      expect(screen.queryByText(/Something went wrong/)).not.toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Verify and connect'})).toBeEnabled();
    }
  );

  it('maps a server-side role error onto the role field', async () => {
    mockRecorded(PIPELINE, bad_arn);

    await openAndSubmitRole();

    expect(await screen.findByText(bad_arn.body.roleArn[0]!)).toBeInTheDocument();
  });
});

it('shows why setup cannot start when the cell is not configured', async () => {
  mockRecorded(PIPELINE, AwsSeerResponses.init_unconfigured);
  renderGlobalModal({organization});

  act(() => openPipelineModal({type: 'integration', provider: 'aws'}));

  expect(
    await screen.findByText(AwsSeerResponses.init_unconfigured.body.detail)
  ).toBeInTheDocument();
});
