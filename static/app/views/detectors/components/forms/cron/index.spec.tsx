import {CronDetectorFixture} from 'sentry-fixture/detectors';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {ProjectFixture} from 'sentry-fixture/project';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {OrganizationStore} from 'sentry/stores/organizationStore';
import {ProjectsStore} from 'sentry/stores/projectsStore';
import {DetectorFormProvider} from 'sentry/views/detectors/components/forms/context';
import DetectorEdit from 'sentry/views/detectors/edit';

import {NewCronDetectorForm} from './index';

describe('Cron detector forms', () => {
  const organization = OrganizationFixture();
  const project = ProjectFixture();

  beforeEach(() => {
    OrganizationStore.init();
    OrganizationStore.onUpdate(organization, {replace: true});
    ProjectsStore.loadInitialData([project]);

    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/workflows/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/monitors-schedule-window/`,
      body: [],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/monitors-schedule-buckets/`,
      body: [],
    });
  });

  const cronForm = (
    <DetectorFormProvider detectorType="monitor_check_in_failure">
      <NewCronDetectorForm />
    </DetectorFormProvider>
  );

  it('renders form sections when no guide is shown', async () => {
    render(cronForm, {organization});

    // Form sections should be visible
    expect(await screen.findByTestId('form-sections')).toBeVisible();

    // Create Monitor button should be present and enabled
    const createButton = screen.getByRole('button', {name: 'Create Monitor'});
    expect(createButton).toBeInTheDocument();
    expect(createButton).toBeEnabled();
  });

  it('hides form sections and disables create button when a platform guide is shown', async () => {
    render(cronForm, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/test/', query: {platform: 'php', guide: 'upsert'}},
      },
    });

    // Wait for render to complete
    await screen.findByText('Step 2 of 2');

    // Form sections should be hidden
    expect(screen.getByTestId('form-sections')).not.toBeVisible();

    // Create Monitor button should be present but disabled
    const createButton = screen.getByRole('button', {name: 'Create Monitor'});
    expect(createButton).toBeInTheDocument();
    expect(createButton).toHaveAttribute('aria-disabled', 'true');
  });

  it('renders issue preview and updates title when name changes', async () => {
    render(cronForm, {organization});

    // Issue preview section should render with fallback title
    expect(await screen.findByTestId('issue-preview-section')).toBeInTheDocument();
    expect(screen.getByText('Cron failure: …')).toBeInTheDocument();
    expect(
      screen.getByText('Your monitor is failing: A missed check-in was detected')
    ).toBeInTheDocument();

    // Edit the monitor name
    expect(
      screen.getByRole('heading', {name: 'New Monitor', level: 1})
    ).toBeInTheDocument();
    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Rename monitor'}));
    const dialog = await screen.findByRole('dialog');
    const nameInput = within(dialog).getByRole('textbox', {name: 'Name'});
    await userEvent.clear(nameInput);
    await userEvent.type(nameInput, 'My Cron Job');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    // Issue preview updates with the new name
    expect(await screen.findByText('Cron failure: My Cron Job')).toBeInTheDocument();
  });

  it('shows form sections and enabled button when guide is set to "manual"', async () => {
    render(cronForm, {
      organization,
      initialRouterConfig: {
        location: {pathname: '/test/', query: {platform: 'php', guide: 'manual'}},
      },
    });

    // Form sections should be visible even with platform set, because guide is "manual"
    expect(await screen.findByText(/Detect/)).toBeInTheDocument();
    expect(screen.getByText(/Issue Ownership/)).toBeInTheDocument();

    // Create Monitor button should be present and enabled
    const createButton = screen.getByRole('button', {name: 'Create Monitor'});
    expect(createButton).toBeInTheDocument();
    expect(createButton).toBeEnabled();
  });

  it('validates the active schedule and preserves values when switching schedule types', async () => {
    const createDetector = MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
      method: 'POST',
      body: CronDetectorFixture({id: '999'}),
    });
    render(cronForm, {organization});

    const schedule = screen.getByRole('textbox', {name: 'Crontab Schedule'});
    await userEvent.clear(schedule);
    await userEvent.type(schedule, '0 12 * * *');

    const scheduleType = screen.getByRole('combobox', {name: 'Schedule Type'});
    await selectEvent.select(scheduleType, 'Interval');
    await userEvent.clear(screen.getByRole('spinbutton', {name: 'Interval Frequency'}));
    await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

    expect(
      await screen.findByText('Enter a whole number of 1 or more.')
    ).toBeInTheDocument();
    expect(createDetector).not.toHaveBeenCalled();

    await selectEvent.select(scheduleType, 'Crontab');
    expect(screen.getByRole('textbox', {name: 'Crontab Schedule'})).toHaveValue(
      '0 12 * * *'
    );
    await userEvent.click(screen.getByRole('button', {name: 'Create Monitor'}));

    await waitFor(() => {
      expect(createDetector).toHaveBeenCalledWith(
        `/organizations/${organization.slug}/projects/${project.id}/detectors/`,
        expect.objectContaining({
          data: expect.objectContaining({
            dataSources: [
              expect.objectContaining({
                config: expect.objectContaining({schedule: '0 12 * * *'}),
              }),
            ],
          }),
        })
      );
    });
  });

  it('saves a changed recovery threshold and preserves cleared margins when editing', async () => {
    const detector = CronDetectorFixture({projectId: project.id});
    const formPath = `/organizations/${organization.slug}/detectors/${detector.id}/`;
    MockApiClient.addMockResponse({url: formPath, body: detector});
    const saveDetector = MockApiClient.addMockResponse({
      url: formPath,
      method: 'PUT',
      body: detector,
    });

    render(<DetectorEdit />, {
      organization,
      initialRouterConfig: {
        route: '/organizations/:orgId/monitors/:detectorId/edit/',
        location: {
          pathname: `/organizations/${organization.slug}/monitors/${detector.id}/edit/`,
        },
      },
    });

    const recovery = await screen.findByRole('spinbutton', {name: 'Recovery Tolerance'});
    expect(recovery).toHaveValue(2);
    await userEvent.clear(recovery);
    await userEvent.type(recovery, '3');
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));

    await waitFor(() => {
      expect(saveDetector).toHaveBeenCalledWith(
        formPath,
        expect.objectContaining({
          data: expect.objectContaining({
            dataSources: [
              expect.objectContaining({
                config: expect.objectContaining({
                  checkin_margin: null,
                  max_runtime: null,
                  recovery_threshold: 3,
                  schedule: '0 0 * * *',
                }),
              }),
            ],
          }),
        })
      );
    });
  });
});
