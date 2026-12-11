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

  const monitor = MonitorFixture({project});
  const monitorEndpoint = getApiUrl(
    '/projects/$organizationIdOrSlug/$projectIdOrSlug/monitors/$monitorIdOrSlug/',
    {
      path: {
        organizationIdOrSlug: organization.slug,
        projectIdOrSlug: monitor.project.slug,
        monitorIdOrSlug: monitor.slug,
      },
    }
  );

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
      url: monitorEndpoint,
      method: 'PUT',
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    await userEvent.clear(screen.getByRole('textbox', {name: 'Name'}));
    await userEvent.clear(screen.getByRole('textbox', {name: 'Crontab Schedule'}));
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Enter a name')).toBeInTheDocument();
    expect(screen.getByText('Enter a crontab schedule.')).toBeInTheDocument();
    expect(submitMock).not.toHaveBeenCalled();
  });

  it('displays human readable schedule', async () => {
    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});

    await userEvent.clear(schedule);
    await userEvent.type(schedule, '5 * * * *');
    expect(screen.getByText('"At 5 minutes past the hour"')).toBeInTheDocument();
  });

  it('submits edited fields', async () => {
    const mockHandleSubmitSuccess = jest.fn();

    render(<MonitorForm monitor={monitor} onSubmitSuccess={mockHandleSubmitSuccess} />, {
      organization,
    });

    const name = screen.getByRole('textbox', {name: 'Name'});
    await userEvent.clear(name);
    await userEvent.type(name, 'My Monitor');

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});
    await userEvent.clear(schedule);
    await userEvent.type(schedule, '5 * * * *');

    await userEvent.type(screen.getByRole('combobox', {name: 'Timezone'}), 'UTC{Enter}');

    const numberFields: Array<[string, string]> = [
      ['Grace Period', '7'],
      ['Max Runtime', '20'],
      ['Failure Tolerance', '4'],
      ['Recovery Tolerance', '3'],
    ];
    for (const [label, value] of numberFields) {
      const input = screen.getByRole('spinbutton', {name: label});
      await userEvent.clear(input);
      await userEvent.type(input, value);
    }

    const submitMock = MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      body: monitor,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(mockHandleSubmitSuccess).toHaveBeenCalledWith(monitor);
    });
    expect(submitMock).toHaveBeenCalledWith(
      monitorEndpoint,
      expect.objectContaining({
        data: {
          name: 'My Monitor',
          slug: monitor.slug,
          project: project.slug,
          owner: `user:${member.user?.id}`,
          config: {
            checkinMargin: 7,
            maxRuntime: 20,
            failureIssueThreshold: 4,
            recoveryThreshold: 3,
            schedule: '5 * * * *',
            scheduleType: 'crontab',
            timezone: 'UTC',
          },
        },
      })
    );
  });

  it('submits an interval schedule without a timezone', async () => {
    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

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
      url: monitorEndpoint,
      method: 'PUT',
      body: monitor,
    });

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(submitMock).toHaveBeenCalledWith(
        monitorEndpoint,
        expect.objectContaining({
          data: expect.objectContaining({
            config: {
              checkinMargin: monitor.config.checkin_margin,
              maxRuntime: monitor.config.max_runtime,
              failureIssueThreshold: monitor.config.failure_issue_threshold,
              recoveryThreshold: monitor.config.recovery_threshold,
              schedule: [2, 'hour'],
              scheduleType: 'interval',
            },
          }),
        })
      );
    });
  });

  it('prefills with an existing monitor', async () => {
    const mockHandleSubmitSuccess = jest.fn();

    if (monitor.config.schedule_type !== ScheduleType.CRONTAB) {
      throw new Error('Fixture is not crontab');
    }

    render(<MonitorForm monitor={monitor} onSubmitSuccess={mockHandleSubmitSuccess} />, {
      organization,
    });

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
      url: monitorEndpoint,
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
      monitorEndpoint,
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
    const errorToast = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      statusCode: 400,
      body: {
        slug: ['The slug "my-monitor" is already in use.'],
        config: {schedule: ['Schedule is invalid']},
      },
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), ' edited');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    expect(await screen.findByText('Schedule is invalid')).toBeInTheDocument();
    expect(
      screen.getByText('The slug "my-monitor" is already in use.')
    ).toBeInTheDocument();
    expect(errorToast).not.toHaveBeenCalled();
  });

  it('shows request errors without a field in a toast', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      statusCode: 400,
      body: {detail: 'Monitor limit reached'},
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), ' edited');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(errorToast).toHaveBeenCalledWith('Monitor limit reached');
    });
  });

  it('shows config errors that have no field in a toast', async () => {
    const errorToast = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      statusCode: 400,
      body: {config: ['Invalid config: bad']},
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), ' edited');
    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(errorToast).toHaveBeenCalledWith('Invalid config: bad');
    });
  });

  it('keeps showing an owner found by search', async () => {
    const searchedMember = MemberFixture({
      id: '2',
      user: UserFixture({id: '2', name: 'Jane Doe', email: 'jane@example.com'}),
    });
    for (const query of ['Jane', `user.id:${searchedMember.user?.id}`]) {
      MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/members/`,
        body: [searchedMember],
        match: [MockApiClient.matchQuery({query})],
      });
    }
    const updateMonitor = MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      body: monitor,
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

    const ownerSelect = screen.getByRole('combobox', {name: 'Owner'});
    await userEvent.type(ownerSelect, 'Jane');
    await userEvent.click(await screen.findByRole('option', {name: 'Jane Doe'}));

    expect(await screen.findByText('Jane Doe')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Save Changes'}));

    await waitFor(() => {
      expect(updateMonitor).toHaveBeenCalledWith(
        expect.anything(),
        expect.objectContaining({
          data: expect.objectContaining({owner: `user:${searchedMember.user?.id}`}),
        })
      );
    });
  });

  it('skips the request when nothing changed', async () => {
    const onSubmitSuccess = jest.fn();
    const updateMonitor = MockApiClient.addMockResponse({
      url: monitorEndpoint,
      method: 'PUT',
      body: monitor,
    });

    render(<MonitorForm monitor={monitor} onSubmitSuccess={onSubmitSuccess} />, {
      organization,
    });

    const saveButton = screen.getByRole('button', {name: 'Save Changes'});
    expect(saveButton).toBeEnabled();
    await userEvent.click(saveButton);

    await waitFor(() => expect(onSubmitSuccess).toHaveBeenCalledWith(monitor));
    expect(updateMonitor).not.toHaveBeenCalled();
  });

  it('filters non-ASCII characters from crontab schedule', async () => {
    render(<MonitorForm monitor={monitor} onSubmitSuccess={jest.fn()} />, {organization});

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
