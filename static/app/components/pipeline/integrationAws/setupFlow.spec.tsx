import {AwsSeerResponses} from 'sentry-fixture/awsSeerResponses';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {openPipelineModal} from 'sentry/components/pipeline/modal';

// These run the real setup dialog against responses recorded from the backend, which
// the step-level specs cannot do: they never see how the dialog finds a step or reads
// an error.
const organization = OrganizationFixture();
const PIPELINE = `/organizations/${organization.slug}/pipeline/integration_pipeline/`;
const VERIFY = `/organizations/${organization.slug}/monitoring-providers/aws/verify-connection/`;
const {init, step1_ok, bad_account_id, verify_ok} = AwsSeerResponses;
const {accountId} = step1_ok.request;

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
  await screen.findByRole('button', {name: 'Launch stack in AWS'});
  return onComplete;
}

async function submitRole() {
  await userEvent.type(screen.getByRole('textbox', {name: 'AWS Account ID'}), accountId);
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
    expect(screen.getByRole('button', {name: 'Launch stack in AWS'})).toHaveAttribute(
      'href',
      init.body.data.quickCreateUrls['us-east-1']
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

  it('maps a server-side account ID error onto the account ID field', async () => {
    // The client accepts any 12 digits, so pair the recorded rejection with a request it
    // would send; the server has the final say.
    mockRecorded(PIPELINE, {...bad_account_id, request: step1_ok.request});

    await openAndSubmitRole();

    expect(
      await screen.findByText(bad_account_id.body.accountId[0]!)
    ).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'AWS Account ID'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
  });
});

it('offers the template download where the template is not published', async () => {
  mockRecorded(PIPELINE, AwsSeerResponses.init_without_quick_create);
  renderGlobalModal({organization});

  act(() => openPipelineModal({type: 'integration', provider: 'aws'}));

  expect(await screen.findByRole('button', {name: 'Download template'})).toBeEnabled();
  expect(
    screen.queryByRole('button', {name: 'Launch stack in AWS'})
  ).not.toBeInTheDocument();
});

it('shows why setup cannot start when the cell is not configured', async () => {
  mockRecorded(PIPELINE, AwsSeerResponses.init_unconfigured);
  renderGlobalModal({organization});

  act(() => openPipelineModal({type: 'integration', provider: 'aws'}));

  expect(
    await screen.findByText(AwsSeerResponses.init_unconfigured.body.detail)
  ).toBeInTheDocument();
});
