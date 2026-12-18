import {AgenticProgressRunFixture} from 'sentry-fixture/agenticProgressRun';
import {GroupFixture} from 'sentry-fixture/group';
import {ProjectFixture} from 'sentry-fixture/project';

import {render, screen, waitFor} from 'sentry-test/reactTestingLibrary';

import {AgenticProgress, AgenticProgressList} from './agenticProgressList';

describe('AgenticProgressList', () => {
  it('renders header content', () => {
    render(<AgenticProgressList stages={[]} header="Progress header" />);

    expect(screen.getByText('Progress header')).toBeInTheDocument();
  });

  it('renders every visible stage status and its notes', () => {
    render(
      <AgenticProgressList
        stages={[
          {stage: 'connect_agent', status: 'completed', eventNote: null, extra: null},
          {
            stage: 'analyze_project',
            status: 'completed',
            eventNote: 'Detected a Next.js application.',
            extra: null,
          },
          {stage: 'create_project', status: 'bypassed', eventNote: null, extra: null},
          {stage: 'instrument_app', status: 'skipped', eventNote: null, extra: null},
          {
            stage: 'plan_test_error',
            status: 'failed',
            eventNote: 'Could not determine a safe test path.',
            extra: null,
          },
          {
            stage: 'send_verification_error',
            status: 'waiting',
            eventNote: 'Open the app to trigger the error.',
            extra: null,
          },
          {
            stage: 'receive_verification_error',
            status: null,
            eventNote: null,
            extra: null,
          },
          {stage: 'prepare_production', status: 'active', eventNote: null, extra: null},
          {
            stage: 'check_stack_trace_quality',
            status: null,
            eventNote: null,
            extra: null,
          },
        ]}
      />
    );

    expect(screen.getByText('Connected agent')).toBeInTheDocument();
    expect(screen.getByText('Confirm test error')).toBeInTheDocument();
    expect(screen.getByText('Analyzed application')).toBeInTheDocument();
    expect(screen.getByText('Create project')).toBeInTheDocument();
    expect(screen.getByText('Instrument app')).toBeInTheDocument();
    expect(screen.getByText('Plan test error')).toBeInTheDocument();
    expect(screen.getByText('Sending test error')).toBeInTheDocument();
    expect(screen.getByText('Preparing for production')).toBeInTheDocument();
    expect(screen.getByText('Detected a Next.js application.')).toBeInTheDocument();
    expect(screen.getAllByText('Done')).toHaveLength(2);
    expect(screen.getByText('Skipped')).toBeInTheDocument();
    expect(screen.getByText('Bypassed')).toBeInTheDocument();
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('Check your agent')).toBeInTheDocument();
    expect(screen.getByText('In progress')).toBeInTheDocument();
    expect(screen.getByText('Check stack traces')).toBeInTheDocument();
  });

  it('sends the user back to their agent when it is waiting on them', () => {
    render(
      <AgenticProgressList
        stages={[
          {stage: 'plan_test_error', status: 'waiting', eventNote: null, extra: null},
        ]}
      />
    );

    expect(screen.getByText('Planning test error')).toBeInTheDocument();
    expect(screen.getByText('Check your agent')).toBeInTheDocument();
    expect(screen.queryByText('Awaiting Input')).not.toBeInTheDocument();
  });

  it.each([
    {status: null, label: 'Instrument app'},
    {status: 'active', label: 'Instrumenting app'},
    {status: 'waiting', label: 'Instrumenting app'},
    {status: 'completed', label: 'Instrumented app'},
    {status: 'skipped', label: 'Instrument app'},
    {status: 'bypassed', label: 'Instrument app'},
    {status: 'failed', label: 'Instrument app'},
  ] as const)('labels a $status step as "$label"', ({status, label}) => {
    render(
      <AgenticProgressList
        stages={[{stage: 'instrument_app', status, eventNote: null, extra: null}]}
      />
    );

    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it.each([
    {status: null, label: 'Create project'},
    {status: 'active', label: 'Creating project'},
    {status: 'completed', label: 'Created project'},
  ] as const)(
    'labels a $status project step as "$label" before projects are known',
    ({status, label}) => {
      render(
        <AgenticProgressList
          stages={[{stage: 'create_project', status, eventNote: null, extra: null}]}
        />
      );

      expect(screen.getByText(label)).toBeInTheDocument();
    }
  );

  it('renders send and confirmation progress as separate rows', () => {
    render(
      <AgenticProgressList
        stages={[
          {
            stage: 'send_verification_error',
            status: 'completed',
            eventNote: 'Sent the test error.',
            extra: null,
          },
          {
            stage: 'receive_verification_error',
            status: 'active',
            eventNote: 'Waiting for Sentry to process the event.',
            extra: null,
          },
        ]}
      />
    );

    expect(screen.getByText('Sent test error')).toBeInTheDocument();
    expect(screen.getByText('Confirming test error')).toBeInTheDocument();
    expect(screen.getByText('In progress')).toBeInTheDocument();
    expect(
      screen.getByText('Waiting for Sentry to process the event.')
    ).toBeInTheDocument();
    expect(screen.getByText('Sent the test error.')).toBeInTheDocument();
  });

  it('renders additional stage content', () => {
    render(
      <AgenticProgressList
        stages={[
          {stage: 'create_project', status: 'completed', eventNote: null, extra: null},
        ]}
        extraContentByStage={{create_project: 'Created 2 projects'}}
      />
    );

    expect(screen.getByText('Created 2 projects')).toBeInTheDocument();
  });

  it('names the project it created', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [ProjectFixture({slug: 'react-frontend', platform: 'javascript-react'})],
    });

    render(
      <AgenticProgress
        run={AgenticProgressRunFixture({
          stages: [
            {
              stage: 'create_project',
              status: 'completed',
              eventNote: null,
              extra: {projectSlugs: ['react-frontend']},
            },
          ],
        })}
      />
    );

    expect(screen.getByText('Created project')).toBeInTheDocument();
    expect(await screen.findByText('react-frontend')).toBeInTheDocument();
    expect(screen.queryByText(/Created 1 project/)).not.toBeInTheDocument();
  });

  it('names every project it created', async () => {
    const projectsRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [
        ProjectFixture({slug: 'react-frontend'}),
        ProjectFixture({slug: 'python-backend'}),
      ],
    });

    render(
      <AgenticProgress
        run={AgenticProgressRunFixture({
          stages: [
            {
              stage: 'create_project',
              status: 'completed',
              eventNote: null,
              extra: {projectSlugs: ['react-frontend', 'python-backend']},
            },
          ],
        })}
      />
    );

    expect(screen.getByText('Created 2 projects')).toBeInTheDocument();
    expect(await screen.findByText('react-frontend')).toBeInTheDocument();
    expect(screen.getByText('python-backend')).toBeInTheDocument();
    expect(screen.getByText(/Last update/)).toBeInTheDocument();
    await waitFor(() => expect(projectsRequest).toHaveBeenCalled());
  });

  it.each([
    {status: 'active', label: 'Creating 2 projects'},
    {status: 'waiting', label: 'Creating 2 projects'},
    {status: 'completed', label: 'Created 2 projects'},
  ] as const)(
    'counts the projects on a $status project step as "$label"',
    async ({status, label}) => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: [
          ProjectFixture({slug: 'react-frontend'}),
          ProjectFixture({slug: 'python-backend'}),
        ],
      });

      render(
        <AgenticProgress
          run={AgenticProgressRunFixture({
            stages: [
              {
                stage: 'create_project',
                status,
                eventNote: null,
                extra: {projectSlugs: ['react-frontend', 'python-backend']},
              },
            ],
          })}
        />
      );

      expect(screen.getByText(label)).toBeInTheDocument();
      expect(await screen.findByText('react-frontend')).toBeInTheDocument();
      expect(screen.getByText('python-backend')).toBeInTheDocument();
    }
  );

  it.each([
    {status: 'failed', tag: 'Failed'},
    {status: 'skipped', tag: 'Skipped'},
    {status: 'bypassed', tag: 'Bypassed'},
  ] as const)(
    'keeps the projects made before a $status project step stopped',
    async ({status, tag}) => {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/projects/',
        body: [
          ProjectFixture({slug: 'react-frontend'}),
          ProjectFixture({slug: 'python-backend'}),
        ],
      });

      render(
        <AgenticProgress
          run={AgenticProgressRunFixture({
            stages: [
              {
                stage: 'create_project',
                status,
                eventNote: null,
                extra: {projectSlugs: ['react-frontend', 'python-backend']},
              },
            ],
          })}
        />
      );

      expect(screen.getByText('Create project')).toBeInTheDocument();
      expect(screen.getByText(tag)).toBeInTheDocument();
      expect(await screen.findByText('react-frontend')).toBeInTheDocument();
      expect(screen.getByText('python-backend')).toBeInTheDocument();
      expect(screen.queryByText(/2 projects/)).not.toBeInTheDocument();
    }
  );

  it('collapses into a summary and hands back the first issue once complete', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [ProjectFixture({slug: 'react-frontend'})],
    });
    const issueRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/issues/4815162342/',
      body: GroupFixture({
        id: '4815162342',
        metadata: {type: 'TypeError', value: 'x is not a function'},
      }),
    });

    render(
      <AgenticProgress
        run={AgenticProgressRunFixture({
          runStatus: 'completed',
          stages: [
            {
              stage: 'create_project',
              status: 'completed',
              eventNote: null,
              extra: {projectSlugs: ['react-frontend']},
            },
            {
              stage: 'receive_verification_error',
              status: 'completed',
              eventNote: null,
              extra: {issueIds: ['4815162342']},
            },
          ],
        })}
      />
    );

    expect(screen.getByText('Setup complete')).toBeInTheDocument();
    expect(await screen.findByText('react-frontend')).toBeInTheDocument();
    expect(screen.queryByText('Confirm test error')).not.toBeInTheDocument();

    expect(await screen.findByText('Check out your first issue')).toBeInTheDocument();
    expect(screen.getByText('TypeError')).toBeInTheDocument();
    expect(screen.getByText('x is not a function')).toBeInTheDocument();
    expect(screen.getByRole('link')).toHaveAttribute(
      'href',
      '/organizations/org-slug/issues/4815162342/?referrer=onboarding-agentic-first-issue'
    );
    expect(issueRequest).toHaveBeenCalled();
  });

  it('leaves the issue card out when the run completed without one', () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/projects/',
      body: [ProjectFixture({slug: 'react-frontend'})],
    });

    render(
      <AgenticProgress
        run={AgenticProgressRunFixture({
          runStatus: 'completed',
          stages: [
            {
              stage: 'receive_verification_error',
              status: 'skipped',
              eventNote: null,
              extra: null,
            },
          ],
        })}
      />
    );

    expect(screen.getByText('Setup complete')).toBeInTheDocument();
    expect(screen.queryByText('Check out your first issue')).not.toBeInTheDocument();
  });

  it('shows the step left for the user when the run completed with one', () => {
    render(
      <AgenticProgress
        run={AgenticProgressRunFixture({
          runStatus: 'completed',
          stages: [
            {
              stage: 'check_stack_trace_quality',
              status: 'waiting',
              eventNote: 'Add SENTRY_AUTH_TOKEN to your CI secrets.',
              extra: null,
            },
          ],
        })}
      />
    );

    expect(screen.getByText('One step left')).toBeInTheDocument();
    expect(
      screen.getByText('Add SENTRY_AUTH_TOKEN to your CI secrets.')
    ).toBeInTheDocument();
    expect(screen.queryByText('Setup complete')).not.toBeInTheDocument();
  });
});
