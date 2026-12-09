import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {
  createMakeStepProps,
  dispatchPipelineMessage,
  setupMockPopup,
} from 'sentry/components/pipeline/testUtils';

import {bitbucketIntegrationPipeline} from '.';

const BitbucketAuthorizeStep = bitbucketIntegrationPipeline.steps[0].component;
const BitbucketForgeConfirmInstallStep = bitbucketIntegrationPipeline.steps[1].component;

const makeStepProps = createMakeStepProps({totalSteps: 1});

let mockPopup: Window;

beforeEach(() => {
  mockPopup = setupMockPopup();
});

afterEach(() => {
  jest.restoreAllMocks();
});

describe('BitbucketAuthorizeStep', () => {
  it('renders the authorize button', () => {
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({
          stepData: {
            authorizeUrl:
              'https://bitbucket.org/site/addons/authorize?descriptor_uri=test',
          },
        })}
      />
    );

    expect(screen.getByRole('button', {name: 'Authorize Bitbucket'})).toBeInTheDocument();
  });

  it('calls advance with JWT on callback', async () => {
    const advance = jest.fn();
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({
          stepData: {
            authorizeUrl:
              'https://bitbucket.org/site/addons/authorize?descriptor_uri=test',
          },
          advance,
        })}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Authorize Bitbucket'}));

    dispatchPipelineMessage({
      source: mockPopup,
      data: {
        _pipeline_source: 'sentry-pipeline',
        jwt: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.test',
      },
    });

    expect(advance).toHaveBeenCalledWith({
      jwt: 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.test',
    });
  });

  it('shows reopen button when waiting for callback', async () => {
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({
          stepData: {
            authorizeUrl:
              'https://bitbucket.org/site/addons/authorize?descriptor_uri=test',
          },
        })}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Authorize Bitbucket'}));

    expect(
      screen.getByRole('button', {name: 'Reopen authorization window'})
    ).toBeInTheDocument();
  });

  it('shows busy state when isAdvancing is true', () => {
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({
          stepData: {
            authorizeUrl:
              'https://bitbucket.org/site/addons/authorize?descriptor_uri=test',
          },
          isAdvancing: true,
        })}
      />
    );

    expect(screen.getByRole('button', {name: 'Authorize Bitbucket'})).toHaveAttribute(
      'aria-busy',
      'true'
    );
  });

  it('disables authorize button when authorizeUrl is not provided', () => {
    render(<BitbucketAuthorizeStep {...makeStepProps({stepData: {}})} />);

    expect(screen.getByRole('button', {name: 'Authorize Bitbucket'})).toBeDisabled();
  });

  it('disables authorize button when isInitializing', () => {
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({stepData: null, isInitializing: true})}
      />
    );

    expect(screen.getByRole('button', {name: 'Authorize Bitbucket'})).toBeDisabled();
  });

  it('shows popup blocked notice when popup fails to open', async () => {
    jest.spyOn(window, 'open').mockReturnValue(null);
    render(
      <BitbucketAuthorizeStep
        {...makeStepProps({
          stepData: {
            authorizeUrl:
              'https://bitbucket.org/site/addons/authorize?descriptor_uri=test',
          },
        })}
      />
    );

    await userEvent.click(screen.getByRole('button', {name: 'Authorize Bitbucket'}));

    expect(screen.getByText(/authorization popup was blocked/)).toBeInTheDocument();
  });
});

describe('BitbucketForgeConfirmInstallStep', () => {
  const stepData = {
    workspace: 'bitbucket.org/acme',
    organization: 'My Org',
    state: 'pipeline-sig',
  };

  it('shows the workspace, organization and a warning without advancing', () => {
    const advance = jest.fn();
    render(<BitbucketForgeConfirmInstallStep {...makeStepProps({stepData, advance})} />);

    expect(
      screen.getByRole('heading', {name: 'Connect Bitbucket to Sentry'})
    ).toBeInTheDocument();
    expect(screen.getByText('bitbucket.org/acme')).toBeInTheDocument();
    expect(screen.getByText(/My Org/)).toBeInTheDocument();
    expect(
      screen.getByText(/If you did not start this installation yourself/)
    ).toBeInTheDocument();
    expect(advance).not.toHaveBeenCalled();
  });

  it('advances with the pipeline state when confirmed', async () => {
    const advance = jest.fn();
    render(<BitbucketForgeConfirmInstallStep {...makeStepProps({stepData, advance})} />);

    await userEvent.click(
      screen.getByRole('button', {name: 'Install Bitbucket integration'})
    );

    expect(advance).toHaveBeenCalledWith({state: 'pipeline-sig'});
    expect(advance).toHaveBeenCalledTimes(1);
  });

  it('disables the install button until step data is available', () => {
    render(<BitbucketForgeConfirmInstallStep {...makeStepProps({stepData: null})} />);

    expect(
      screen.getByRole('button', {name: 'Install Bitbucket integration'})
    ).toBeDisabled();
  });
});
