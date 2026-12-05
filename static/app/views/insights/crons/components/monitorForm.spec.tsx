import {MemberFixture} from 'sentry-fixture/member';
import {MonitorFixture} from 'sentry-fixture/monitor';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TeamFixture} from 'sentry-fixture/team';
import {UserFixture} from 'sentry-fixture/user';

import {initializeOrg} from 'sentry-test/initializeOrg';
import {
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {ScheduleType} from 'sentry/views/insights/crons/types';

import {MonitorForm} from './monitorForm';

describe('MonitorForm', () => {
  const organization = OrganizationFixture();

  const member = MemberFixture({user: UserFixture({name: 'John Smith'})});
  const team = TeamFixture({slug: 'test-team'});
  const {project} = initializeOrg({organization});

  const createEndpoint = getApiUrl('/organizations/$organizationIdOrSlug/monitors/', {
    path: {organizationIdOrSlug: organization.slug},
  });

  beforeEach(() => {
    OrganizationStore.onUpdate(organization, {replace: true});
    ProjectsStore.loadInitialData([project]);

    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [member],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [team],
    });
  });

  it('shows validation errors on required fields when saving', async () => {
    const submitMock = MockApiClient.addMockResponse({
      url: createEndpoint,
      method: 'POST',
    });

    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    await userEvent.clear(screen.getByRole('textbox', {name: 'Crontab Schedule'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Enter a name')).toBeInTheDocument();
    expect(screen.getByText('Select a project')).toBeInTheDocument();
    expect(screen.getByText('Enter a crontab schedule.')).toBeInTheDocument();
    expect(submitMock).not.toHaveBeenCalled();
  });

  it('displays human readable schedule', async () => {
    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});

    await userEvent.clear(schedule);
    await userEvent.type(schedule, '5 * * * *');
    expect(screen.getByText('"At 5 minutes past the hour"')).toBeInTheDocument();
  });

  it('submits a new monitor', async () => {
    const mockHandleSubmitSuccess = jest.fn();

    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={mockHandleSubmitSuccess}
      />,
      {organization}
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), 'My Monitor');

    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Project'}),
      project.slug
    );

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});
    await userEvent.clear(schedule);
    await userEvent.type(schedule, '5 * * * *');

    await userEvent.type(
      screen.getByRole('combobox', {name: 'Timezone'}),
      'Los Angeles{Enter}'
    );

    await userEvent.type(screen.getByRole('spinbutton', {name: 'Grace Period'}), '5');
    await userEvent.type(screen.getByRole('spinbutton', {name: 'Max Runtime'}), '20');

    await userEvent.type(
      screen.getByRole('spinbutton', {name: 'Failure Tolerance'}),
      '4'
    );
    await userEvent.type(
      screen.getByRole('spinbutton', {name: 'Recovery Tolerance'}),
      '2'
    );

    await selectEvent.select(screen.getByRole('combobox', {name: 'Owner'}), 'John Smith');

    const submitMock = MockApiClient.addMockResponse({
      url: createEndpoint,
      method: 'POST',
      body: MonitorFixture({project}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(mockHandleSubmitSuccess).toHaveBeenCalled();
    });
    expect(submitMock).toHaveBeenCalledWith(
      createEndpoint,
      expect.objectContaining({
        data: {
          name: 'My Monitor',
          project: 'project-slug',
          owner: `user:${member.user?.id}`,
          config: {
            checkinMargin: 5,
            maxRuntime: 20,
            failureIssueThreshold: 4,
            recoveryThreshold: 2,
            schedule: '5 * * * *',
            scheduleType: 'crontab',
            timezone: 'America/Los_Angeles',
          },
        },
      })
    );
  });

  it('submits an interval schedule without a timezone', async () => {
    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), 'My Monitor');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Project'}),
      project.slug
    );
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Schedule Type'}),
      'Interval'
    );

    const frequency = screen.getByRole('spinbutton', {name: 'Interval Frequency'});
    await userEvent.clear(frequency);
    await userEvent.type(frequency, '2');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Interval Type'}),
      'hours'
    );

    const submitMock = MockApiClient.addMockResponse({
      url: createEndpoint,
      method: 'POST',
      body: MonitorFixture({project}),
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(submitMock).toHaveBeenCalledWith(
        createEndpoint,
        expect.objectContaining({
          data: expect.objectContaining({
            config: {
              checkinMargin: null,
              maxRuntime: null,
              failureIssueThreshold: null,
              recoveryThreshold: null,
              schedule: [2, 'hour'],
              scheduleType: 'interval',
            },
          }),
        })
      );
    });
  });

  it('prefills with an existing monitor', async () => {
    const monitor = MonitorFixture({project});
    const mockHandleSubmitSuccess = jest.fn();

    const apiEndpoint = getApiUrl(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/monitors/$monitorIdOrSlug/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: monitor.project.slug,
          monitorIdOrSlug: monitor.slug,
        },
      }
    );

    if (monitor.config.schedule_type !== ScheduleType.CRONTAB) {
      throw new Error('Fixture is not crontab');
    }

    render(
      <MonitorForm
        monitor={monitor}
        apiMethod="PUT"
        apiEndpoint={apiEndpoint}
        onSubmitSuccess={mockHandleSubmitSuccess}
      />,
      {organization}
    );

    // Name and slug
    expect(screen.getByRole('textbox', {name: 'Name'})).toHaveValue(monitor.name);
    expect(screen.getByRole('textbox', {name: 'Slug'})).toHaveValue(monitor.slug);

    // Project
    expect(screen.getByRole('combobox', {name: 'Project'})).toBeDisabled();
    expect(screen.getByText(project.slug)).toBeInTheDocument();

    // Schedule type
    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Schedule Type'}));
    const crontabOption = screen.getByRole('option', {name: 'Crontab'});
    expect(crontabOption).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{Escape}');

    // Schedule value
    expect(screen.getByRole('textbox', {name: 'Crontab Schedule'})).toHaveValue(
      monitor.config.schedule
    );

    // Schedule timezone
    expect(screen.getByRole('combobox', {name: 'Timezone'})).toHaveAccessibleDescription(
      /^Selected: America Los Angeles\b/
    );

    // Margins
    expect(screen.getByRole('spinbutton', {name: 'Grace Period'})).toHaveValue(5);
    expect(screen.getByRole('spinbutton', {name: 'Max Runtime'})).toHaveValue(10);

    // Tolerances
    expect(screen.getByRole('spinbutton', {name: 'Failure Tolerance'})).toHaveValue(2);
    expect(screen.getByRole('spinbutton', {name: 'Recovery Tolerance'})).toHaveValue(2);

    // Ownership
    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Owner'}));
    const ownerOption = await screen.findByRole('option', {name: member.user?.name});
    expect(ownerOption).toHaveAttribute('aria-selected', 'true');
    await userEvent.keyboard('{Escape}');

    expect(
      screen.getByRole('link', {name: 'Customize notification configuration in Alerts'})
    ).toHaveAttribute(
      'href',
      `/organizations/${organization.slug}/issues/alerts/rules/${monitor.project.slug}/${monitor.config.alert_rule_id}/`
    );

    const submitMock = MockApiClient.addMockResponse({
      url: apiEndpoint,
      method: 'PUT',
      body: monitor,
    });

    // Change Failure Tolerance
    await userEvent.clear(screen.getByRole('spinbutton', {name: 'Failure Tolerance'}));
    await userEvent.type(
      screen.getByRole('spinbutton', {name: 'Failure Tolerance'}),
      '10'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(mockHandleSubmitSuccess).toHaveBeenCalledWith(monitor);
    });
    expect(submitMock).toHaveBeenCalledWith(
      apiEndpoint,
      expect.objectContaining({
        data: {
          name: monitor.name,
          slug: monitor.slug,
          project: monitor.project.slug,
          owner: `user:${member.user?.id}`,
          config: {
            maxRuntime: monitor.config.max_runtime,
            checkinMargin: monitor.config.checkin_margin,
            recoveryThreshold: monitor.config.recovery_threshold,
            schedule: monitor.config.schedule,
            scheduleType: monitor.config.schedule_type,
            timezone: monitor.config.timezone,
            failureIssueThreshold: 10,
          },
        },
      })
    );
  });

  it('shows nested config errors from the server on their fields', async () => {
    const monitor = MonitorFixture({project});
    const errorToast = jest.spyOn(toast, 'error');
    const apiEndpoint = getApiUrl(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/monitors/$monitorIdOrSlug/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: monitor.project.slug,
          monitorIdOrSlug: monitor.slug,
        },
      }
    );
    MockApiClient.addMockResponse({
      url: apiEndpoint,
      method: 'PUT',
      statusCode: 400,
      body: {
        slug: ['The slug "my-monitor" is already in use.'],
        config: {schedule: ['Schedule is invalid']},
      },
    });

    render(
      <MonitorForm
        monitor={monitor}
        apiMethod="PUT"
        apiEndpoint={apiEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Schedule is invalid')).toBeInTheDocument();
    expect(
      screen.getByText('The slug "my-monitor" is already in use.')
    ).toBeInTheDocument();
    expect(errorToast).not.toHaveBeenCalled();
  });

  it('shows slug errors on the name when creating a monitor', async () => {
    MockApiClient.addMockResponse({
      url: createEndpoint,
      method: 'POST',
      statusCode: 400,
      body: {slug: ['The slug "my-monitor" is already in use.']},
    });

    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), 'My Monitor');
    await selectEvent.select(
      screen.getByRole('combobox', {name: 'Project'}),
      project.slug
    );
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(
      await screen.findByText('The slug "my-monitor" is already in use.')
    ).toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Slug'})).not.toBeInTheDocument();
  });

  it('shows request errors without a field in a toast', async () => {
    const monitor = MonitorFixture({project});
    const errorToast = jest.spyOn(toast, 'error');
    const apiEndpoint = getApiUrl(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/monitors/$monitorIdOrSlug/',
      {
        path: {
          organizationIdOrSlug: organization.slug,
          projectIdOrSlug: monitor.project.slug,
          monitorIdOrSlug: monitor.slug,
        },
      }
    );
    MockApiClient.addMockResponse({
      url: apiEndpoint,
      method: 'PUT',
      statusCode: 400,
      body: {detail: 'Monitor limit reached'},
    });

    render(
      <MonitorForm
        monitor={monitor}
        apiMethod="PUT"
        apiEndpoint={apiEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(errorToast).toHaveBeenCalledWith('Monitor limit reached');
    });
  });

  it('filters non-ASCII characters from crontab schedule', async () => {
    render(
      <MonitorForm
        apiMethod="POST"
        apiEndpoint={createEndpoint}
        onSubmitSuccess={jest.fn()}
      />,
      {organization}
    );

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});

    // Fire a single change event with mixed ASCII and non-ASCII characters.
    // Using fireEvent.change instead of userEvent.type avoids cursor desync
    // caused by the input dropping characters from the controlled value mid-type.
    fireEvent.change(schedule, {target: {value: '5 * * * *😀中文'}});

    await waitFor(() => {
      expect(schedule).toHaveValue('5 * * * *');
    });
  });
});
