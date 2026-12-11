import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {createMakeStepProps} from 'sentry/components/pipeline/testUtils';

import {vercelIntegrationPipeline} from '.';

const VercelOAuthStep = vercelIntegrationPipeline.steps[0].component;
const VercelConfirmInstallStep = vercelIntegrationPipeline.steps[1].component;

const makeStepProps = createMakeStepProps({totalSteps: 2});

describe('VercelOAuthStep', () => {
  it('auto-advances with the pipeline state', () => {
    const advance = jest.fn();
    render(
      <VercelOAuthStep {...makeStepProps({stepData: {state: 'pipeline-sig'}, advance})} />
    );

    expect(advance).toHaveBeenCalledWith({state: 'pipeline-sig'});
    expect(advance).toHaveBeenCalledTimes(1);
    expect(screen.getByText('Loading your Vercel account...')).toBeInTheDocument();
  });

  it('does not advance until stepData is available', () => {
    const advance = jest.fn();
    render(<VercelOAuthStep {...makeStepProps({stepData: null, advance})} />);

    expect(advance).not.toHaveBeenCalled();
  });
});

describe('VercelConfirmInstallStep', () => {
  const stepData = {
    accountId: 'team_123',
    accountName: 'My Team',
    accountSlug: 'my-team',
    accountType: 'team' as const,
    organization: 'My Org',
  };

  it('shows the account being connected and waits for a click', async () => {
    const advance = jest.fn();
    render(
      <VercelConfirmInstallStep {...makeStepProps({stepData, advance, stepIndex: 1})} />
    );

    expect(screen.getByText('My Team')).toBeInTheDocument();
    expect(screen.getByText(/\(my-team\) Vercel team to the/)).toBeInTheDocument();
    expect(screen.getByText('My Org')).toBeInTheDocument();
    expect(advance).not.toHaveBeenCalled();

    await userEvent.click(
      screen.getByRole('button', {name: 'Install Vercel integration'})
    );
    expect(advance).toHaveBeenCalledWith({accountId: 'team_123'});
  });

  it('calls a personal account an account', () => {
    render(
      <VercelConfirmInstallStep
        {...makeStepProps({
          stepData: {
            ...stepData,
            accountName: 'Jane',
            accountSlug: 'jane',
            accountType: 'user' as const,
          },
          stepIndex: 1,
        })}
      />
    );

    expect(screen.getByText('Jane')).toBeInTheDocument();
    expect(screen.getByText(/\(jane\) Vercel account to the/)).toBeInTheDocument();
  });
});
